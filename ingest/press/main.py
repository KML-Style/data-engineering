import argparse
import time

if __package__:
    from .core import save_bronze
    from .sources import SOURCES
    from .extractor import extract_article
    from .storage import PressStore, close_mongodb, get_press_store
else:
    from core import save_bronze
    from sources import SOURCES
    from extractor import extract_article
    from storage import PressStore, close_mongodb, get_press_store


def main(limit_per_source=None, store: PressStore | None = None):
    if limit_per_source is not None and limit_per_source < 0:
        raise ValueError("limit_per_source must be zero or greater")
    database = get_press_store() if store is None else store
    database.ping()
    seen = set()
    for source in SOURCES:
        try:
            articles = source.collect()
        except Exception as e:
            print(f"[{source.name}] collecte impossible : {e}")
            continue                     # avoid blocking by other sources
        save_bronze(source.name, articles, store=database)

        if not getattr(source, "extract_content", True):
            print(
                f"[{source.name}] {len(articles)} articles indexés "
                "(métadonnées uniquement)"
            )
            continue

        existing_ids = database.bronze_content_ids(
            [article["id"] for article in articles]
        )
        todo = [
            article
            for article in articles
            if article["id"] not in seen and article["id"] not in existing_ids
        ]
        seen.update(a["id"] for a in articles)
        if limit_per_source is not None:
            todo = todo[:limit_per_source]

        ok = 0
        for a in todo:
            ok += bool(extract_article(a, store=database))
            time.sleep(0.5)
        print(f"[{source.name}] {len(articles)} trouvés, {ok}/{len(todo)} extraits")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Collect Maxifoot Ligue 1 archive articles into MongoDB."
    )
    parser.add_argument(
        "--limit-per-source",
        type=int,
        help="Limit content fetching per archive page; metadata is collected for every page.",
    )
    args = parser.parse_args()
    try:
        main(limit_per_source=args.limit_per_source)
    except ValueError as exc:
        parser.error(str(exc))
    finally:
        close_mongodb()