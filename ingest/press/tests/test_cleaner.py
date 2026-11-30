import hashlib
import json
import unittest
from typing import Any, Iterable, Mapping
from unittest.mock import Mock, patch

import requests

from ingest.press.cleaner import (
    LLMConfig,
    SYSTEM_PROMPT,
    _extract_explicit_statements,
    _enrich_statements,
    _llm_source_data,
    _speech_candidate_paragraphs,
    _validate_extraction,
    load_llm_config,
    process_articles,
)
from ingest.press.storage import PressStore


class MemoryStore:
    def __init__(self):
        self.bronze = {}
        self.bronze_lists = {}
        self.silver = {}
        self.states = {}

    def ping(self) -> None:
        pass

    def upsert_bronze_list(
        self,
        source_name: str,
        articles: Iterable[Mapping[str, Any]],
    ) -> None:
        self.bronze_lists[source_name] = [article["id"] for article in articles]

    def upsert_bronze_articles(
        self,
        articles: Iterable[Mapping[str, Any]],
    ) -> int:
        count = 0
        for article in articles:
            self.bronze.setdefault(article["id"], {}).update(article)
            count += 1
        return count

    def bronze_content_ids(self, article_ids: list[str]) -> set[str]:
        return {
            article_id
            for article_id in article_ids
            if isinstance(self.bronze.get(article_id, {}).get("content"), str)
        }

    def iter_bronze_articles(self) -> Iterable[dict[str, Any]]:
        for article_id in sorted(self.bronze):
            article = self.bronze[article_id]
            if isinstance(article.get("content"), str):
                yield dict(article)

    def replace_bronze_article(self, article: Mapping[str, Any]) -> None:
        self.bronze[article["id"]] = dict(article)

    def get_silver_article(self, article_id: str) -> dict[str, Any] | None:
        article = self.silver.get(article_id)
        return dict(article) if article else None

    def replace_silver_article(self, article: Mapping[str, Any]) -> None:
        self.silver[article["id"]] = dict(article)

    def delete_silver_article(self, article_id: str) -> None:
        self.silver.pop(article_id, None)

    def get_cleaning_state(self, article_id: str) -> dict[str, Any] | None:
        state = self.states.get(article_id)
        return dict(state) if state else None

    def replace_cleaning_state(
        self,
        article_id: str,
        state: Mapping[str, Any],
    ) -> None:
        self.states[article_id] = dict(state)


class CleanerTests(unittest.TestCase):
    def setUp(self):
        self.content = (
            "Après le match, le joueur a déclaré : « Nous avons tout donné. »"
        )
        self.statement = {
            "excerpt": "« Nous avons tout donné. »",
            "context": self.content,
            "speaker": "Le joueur",
            "kind": "direct",
        }
        self.article = {
            "id": "article-1",
            "source": "Maxifoot",
            "title": "Réaction après le match",
            "url": "https://example.test/article",
            "published": "2025-07-01",
            "content": self.content,
            "video": None,
            "has_video": False,
            "extraction_status": "success",
        }
        self.config = LLMConfig(
            api_url="http://localhost:11434/v1/chat/completions",
            model="test-model",
        )

    def _response(self, extraction):
        response = Mock()
        response.json.return_value = {
            "choices": [{"message": {"content": json.dumps(extraction)}}]
        }
        response.raise_for_status = Mock()
        return response

    def _cached_state(self, article, kept):
        input_hash = hashlib.sha256(
            json.dumps(
                _llm_source_data(article),
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()
        return {
            "model": self.config.model,
            "input_sha256": input_hash,
            "endpoint_sha256": hashlib.sha256(
                self.config.api_url.encode("utf-8")
            ).hexdigest(),
            "prompt_sha256": hashlib.sha256(
                SYSTEM_PROMPT.encode("utf-8")
            ).hexdigest(),
            "kept": kept,
        }

    def test_validates_verbatim_statement_and_rejects_hallucinated_excerpt(self):
        result = _validate_extraction(
            {"statements": [self.statement], "video_is_speech": False},
            self.content,
        )
        self.assertEqual(result["statements"], [self.statement])

        result = _validate_extraction(
            {"statements": [], "video_is_speech": " FALSE "},
            self.content,
        )
        self.assertFalse(result["video_is_speech"])

        invalid = {
            **self.statement,
            "excerpt": "« Un texte inventé. »",
        }
        result = _validate_extraction(
            {"statements": [invalid], "video_is_speech": False},
            self.content,
        )
        self.assertEqual(result["statements"], [])

        multiple_paragraphs = self.content + "\nUn autre paragraphe."
        invalid_context = {**self.statement, "context": multiple_paragraphs}
        result = _validate_extraction(
            {"statements": [invalid_context], "video_is_speech": False},
            multiple_paragraphs,
        )
        self.assertEqual(result["statements"], [])

    def test_extracts_quoted_passages_with_their_original_paragraphs(self):
        content = (
            "Pas de citation ici.\n"
            "Après le match, le joueur a dit : « Nous avons tout donné. »\n"
            "Le coach a répondu : “On va continuer.”"
        )

        statements = _extract_explicit_statements(content)

        self.assertEqual(
            statements,
            [
                {
                    "excerpt": "« Nous avons tout donné. »",
                    "context": "Après le match, le joueur a dit : « Nous avons tout donné. »",
                    "speaker": None,
                    "kind": "direct",
                },
                {
                    "excerpt": "“On va continuer.”",
                    "context": "Le coach a répondu : “On va continuer.”",
                    "speaker": None,
                    "kind": "direct",
                },
            ],
        )

    def test_ignores_comment_prompts_but_keeps_article_quotes(self):
        content = (
            "Après le match, le joueur a déclaré : « Nous avons tout donné. »\n"
            "Pour vous, l'OM doit-il garder Paixão ? N'hésitez pas à réagir "
            "dans la zone «Ajouter un commentaire» ...\n"
            "Vous pouvez laisser un message dans la zone "
            "«Ajouter un commentaire» ..."
        )

        statements = _extract_explicit_statements(content)

        self.assertEqual(len(statements), 1)
        self.assertEqual(statements[0]["excerpt"], "« Nous avons tout donné. »")

    def test_enriches_quote_speaker_and_clearly_linked_match_date(self):
        article = {
            "title": "PSG : Luis Enrique donne une première indication sur le mercato",
            "published": "2026-04-21",
            "content": (
                "A la veille de la réception de Nantes, Luis Enrique a parlé "
                "du mercato.\n"
                "Dimanche, Luis Enrique avait décidé de titulariser des "
                "«remplaçants» face à l'Olympique Lyonnais (1-2).\n"
                "«On a gagné les compétitions grâce à ces joueurs» , a expliqué "
                "Luis Enrique.\n"
                "Reste que ce revers face à Lyon relance le débat. "
                "«Ça aurait été ridicule de signer beaucoup de joueurs» , "
                "a-t-il poursuivi."
            ),
        }

        statements = _enrich_statements(
            _extract_explicit_statements(article["content"]),
            article,
        )

        self.assertEqual(len(statements), 2)
        self.assertEqual(statements[0]["speaker"], "Luis Enrique")
        self.assertFalse(statements[0]["speaker_inferred"])
        self.assertIsNone(statements[0]["match"])
        self.assertEqual(statements[1]["speaker"], "Luis Enrique")
        self.assertTrue(statements[1]["speaker_inferred"])
        self.assertEqual(
            statements[1]["match"],
            "Paris Saint-Germain vs Olympique Lyonnais (1-2)",
        )
        self.assertEqual(statements[1]["match_date"], "2026-04-19")

    def test_infers_speaker_from_nearby_role_context(self):
        article = {
            "title": "PSG : Chevalier, l'ombre d'un doute ?",
            "content": (
                "Lucas Chevalier peut se sentir soutenu par son entraîneur "
                "Luis Enrique.\n"
                "«Il a encaissé un but, je suis content pour lui et nous avons "
                "beaucoup de confiance en lui», a assuré l'ex-coach du "
                "FC Barcelone."
            ),
        }

        statement = _enrich_statements(
            _extract_explicit_statements(article["content"]),
            article,
        )[0]

        self.assertEqual(statement["speaker"], "Luis Enrique")
        self.assertTrue(statement["speaker_inferred"])

    def test_selects_only_paragraphs_with_speech_cues_for_llm(self):
        content = (
            "Le match s'est terminé sur un score nul.\n"
            "L'entraîneur a expliqué que son équipe devait progresser.\n"
            "La prochaine rencontre aura lieu samedi."
        )

        self.assertEqual(
            _speech_candidate_paragraphs(content),
            ["L'entraîneur a expliqué que son équipe devait progresser."],
        )

    def test_repairs_cached_comment_prompts_without_llm(self):
        articles = [
            {
                **self.article,
                "id": "article-1",
                "content": (
                    "Le joueur a déclaré : « Nous avons tout donné. »\n"
                    "Pour vous, qui est le meilleur ? N'hésitez pas à réagir "
                    "dans la zone «Ajouter un commentaire» ..."
                ),
            },
            {
                **self.article,
                "id": "article-2",
                "content": (
                    "L'entraîneur a expliqué son choix.\n"
                    "N'hésitez pas à réagir dans la zone «commentaires»."
                ),
            },
            {
                **self.article,
                "id": "article-3",
                "content": (
                    "«Nous avions besoin de rester unis et de jouer ensemble "
                    "pour obtenir ce résultat important.»"
                ),
            },
        ]
        store: PressStore = MemoryStore()
        store.upsert_bronze_articles(articles)

        for article in articles:
            article_id = article["id"]
            store.states[article_id] = self._cached_state(
                article,
                kept=article_id != "article-3",
            )
            if article_id == "article-3":
                continue
            statements = _extract_explicit_statements(article["content"])
            if article_id == "article-1":
                statements.append(
                    {
                        "excerpt": "«Ajouter un commentaire»",
                        "context": article["content"].splitlines()[-1],
                        "speaker": None,
                        "kind": "direct",
                    }
                )
            else:
                statements = [
                    {
                        "excerpt": "«commentaires»",
                        "context": article["content"].splitlines()[-1],
                        "speaker": None,
                        "kind": "direct",
                    }
                ]
            cleaned = {
                key: value
                for key, value in article.items()
                if key not in ("content", "extraction_status", "has_video", "video")
            }
            cleaned.update(
                {
                    "statements": statements,
                    "video": None,
                    "has_video": False,
                    "extraction_method": "rules",
                }
            )
            store.replace_silver_article(cleaned)

        post = Mock()
        counts = process_articles(self.config, post=post, store=store)

        self.assertEqual(
            counts,
            {
                "processed": 3,
                "kept": 2,
                "filtered": 1,
                "skipped": 0,
                "failed": 0,
            },
        )
        post.assert_not_called()
        self.assertEqual(len(store.silver["article-1"]["statements"]), 1)
        self.assertEqual(
            store.silver["article-1"]["statements"][0]["kind"],
            "direct",
        )
        self.assertNotIn("article-2", store.silver)
        self.assertEqual(len(store.silver["article-3"]["statements"]), 1)
        self.assertIsNone(store.silver["article-3"]["statements"][0]["speaker"])
        self.assertFalse(store.states["article-2"]["kept"])

    def test_process_writes_only_relevant_articles_and_resumes(self):
        irrelevant_article = {
            **self.article,
            "id": "article-2",
            "title": "Actualité sans déclaration",
            "content": (
                "Le débat sur ce choix a été relancé. "
                "L'entraîneur a expliqué que son équipe devait progresser."
            ),
        }
        irrelevant = {
            "statements": [
                {
                    "excerpt": "A paraphrased claim.",
                    "context": irrelevant_article["content"],
                    "speaker": None,
                    "kind": "indirect",
                }
            ],
            "video_is_speech": False,
        }
        post = Mock(return_value=self._response(irrelevant))
        store: PressStore = MemoryStore()
        store.upsert_bronze_articles([self.article, irrelevant_article])

        counts = process_articles(self.config, post=post, store=store)

        self.assertEqual(
            counts,
            {
                "processed": 2,
                "kept": 1,
                "filtered": 1,
                "skipped": 0,
                "failed": 0,
            },
        )
        self.assertEqual(post.call_count, 1)
        self.assertFalse(post.call_args_list[0].kwargs["json"]["think"])
        self.assertEqual(
            post.call_args_list[0].kwargs["json"]["response_format"],
            {"type": "json_object"},
        )
        self.assertEqual(post.call_args_list[0].kwargs["json"]["temperature"], 0.2)
        self.assertEqual(
            post.call_args_list[0].kwargs["json"]["frequency_penalty"],
            0.2,
        )
        cleaned = store.silver["article-1"]
        self.assertNotIn("content", cleaned)
        self.assertEqual(
            cleaned["statements"],
            [
                {
                    "excerpt": "« Nous avons tout donné. »",
                    "context": self.content,
                    "speaker": None,
                    "kind": "direct",
                    "speaker_inferred": False,
                    "match": None,
                    "match_date": None,
                }
            ],
        )
        self.assertEqual(cleaned["extraction_method"], "rules")
        self.assertNotIn("llm_model", cleaned)
        self.assertNotIn("article-2", store.silver)
        self.assertEqual(store.states["article-2"]["model"], self.config.model)

        resumed = process_articles(self.config, post=post, store=store)
        self.assertEqual(resumed["skipped"], 2)
        self.assertEqual(post.call_count, 1)

        store.silver.pop("article-1")
        regenerated = process_articles(self.config, post=post, store=store)
        self.assertEqual(regenerated["processed"], 1)
        self.assertIn("article-1", store.silver)
        self.assertEqual(post.call_count, 1)

    def test_speech_cue_without_debate_does_not_call_llm(self):
        article = {
            **self.article,
            "content": "L'entraîneur a expliqué son choix.\n« C'est dur. »",
        }
        store: PressStore = MemoryStore()
        store.upsert_bronze_articles([article])
        post = Mock()

        counts = process_articles(self.config, post=post, store=store)

        self.assertEqual(
            counts,
            {
                "processed": 1,
                "kept": 0,
                "filtered": 1,
                "skipped": 0,
                "failed": 0,
            },
        )
        post.assert_not_called()

    def test_invalid_llm_schema_does_not_stop_later_articles(self):
        llm_article = {
            **self.article,
            "id": "article-1",
            "content": "Le débat sur ce choix continue : l'entraîneur a expliqué son choix.",
        }
        quoted_article = {
            **self.article,
            "id": "article-2",
            "content": "Le coach a déclaré : « Nous avons tout donné. »",
        }
        store: PressStore = MemoryStore()
        store.upsert_bronze_articles([llm_article, quoted_article])
        post = Mock(
            return_value=self._response(
                {"statements": [], "video_is_speech": None}
            )
        )

        counts = process_articles(self.config, post=post, store=store)

        self.assertEqual(
            counts,
            {
                "processed": 1,
                "kept": 1,
                "filtered": 0,
                "skipped": 0,
                "failed": 1,
            },
        )
        self.assertNotIn("article-1", store.states)
        self.assertIn("article-2", store.silver)
        post.assert_called_once()

    def test_llm_http_error_does_not_stop_later_articles(self):
        llm_article = {
            **self.article,
            "id": "article-1",
            "content": "Le débat sur ce choix continue : l'entraîneur a expliqué son choix.",
        }
        quoted_article = {
            **self.article,
            "id": "article-2",
            "content": "Le coach a déclaré : « Nous avons tout donné. »",
        }
        store: PressStore = MemoryStore()
        store.upsert_bronze_articles([llm_article, quoted_article])
        post = Mock(
            side_effect=requests.exceptions.HTTPError(
                "500 Server Error: Internal Server Error"
            )
        )

        counts = process_articles(self.config, post=post, store=store)

        self.assertEqual(
            counts,
            {
                "processed": 1,
                "kept": 1,
                "filtered": 0,
                "skipped": 0,
                "failed": 1,
            },
        )
        self.assertNotIn("article-1", store.states)
        self.assertIn("article-2", store.silver)
        post.assert_called_once()

    def test_keeps_video_metadata_only_when_speech_is_indicated(self):
        video = {"url": "https://example.test/video"}
        article = {
            **self.article,
            "content": (
                "Le débat autour de cette vidéo d'interview après le match "
                "continue."
            ),
            "video": video,
        }
        post = Mock(
            return_value=self._response(
                {"statements": [], "video_is_speech": True}
            )
        )
        store: PressStore = MemoryStore()
        store.upsert_bronze_articles([article])

        process_articles(self.config, post=post, store=store)

        cleaned = store.silver["article-1"]
        self.assertEqual(cleaned["video"], video)
        self.assertTrue(cleaned["has_video"])

    def test_llm_configuration_requires_endpoint_and_model(self):
        with self.assertRaisesRegex(ValueError, "LLM_API_URL, LLM_MODEL"):
            load_llm_config({})

        config = load_llm_config(
            {
                "LLM_API_URL": "http://localhost:11434/v1/chat/completions",
                "LLM_MODEL": "local-model",
                "LLM_API_KEY": "",
            }
        )
        self.assertIsNone(config.api_key)
        self.assertEqual(config.model, "local-model")

    def test_loads_dotenv_without_overriding_environment(self):
        with patch("ingest.press.cleaner.load_dotenv") as load_dotenv, patch.dict(
            "os.environ",
            {
                "LLM_API_URL": "http://localhost:11434/v1/chat/completions",
                "LLM_MODEL": "qwen3:8b",
            },
            clear=True,
        ):
            config = load_llm_config()

        load_dotenv.assert_called_once_with(override=False)
        self.assertEqual(config.model, "qwen3:8b")


if __name__ == "__main__":
    unittest.main()
