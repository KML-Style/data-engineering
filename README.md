# data-engineering

## DataFoot Pipeline

## Press pipeline

The pipeline stores data from the press in MongoDB using following collections :

- `banality_bronze.raw_articles`: one document per source article, including
  the fetched article content.
- `banality_bronze.raw_lists`: one document per archive page, with its source
  name and collected article IDs.
- `banality_silver.cleaned_articles`: cleaned article metadata and extracted
  statements.
- `banality_silver.cleaning_state`: per-article hashes and model information
  used to resume cleaning without repeating unchanged LLM requests.

Set MongoDB driver URI from Atlas into the root
`.env` file as `MONGODB_URI`.

The pipeline currently collects Maxifoot Ligue 1 archive articles for
the 2024-2025 season.

To fetch and clean articles :

```powershell
python -m ingest.press.main
python -m ingest.press.cleaner
```

The cleaner first scans the full article content for explicit quotations,
keeping each with its original paragraph and excluding comment-area prompts
such as “Ajouter un commentaire” and short, unattributed editorial scare
quotes. Each statement includes a speaker when available;
`speaker_inferred` distinguishes names inferred from nearby context or the
headline from explicit attributions. A `match` and `match_date` are added when
the statement's context clearly refers to a fixture. Relative weekdays are
resolved from the article publication date; unclear links remain `null`.
If no quote is found, the cleaner calls the LLM only when the article also
contains a debate cue (`débat`, `controverse`, `polémique`, or `clash`) and a
speech cue. Other articles use deterministic extraction and avoid LLM calls.
Ambiguous short or unattributed quotes outside those articles may be filtered
instead of sent to the model.
Video links are kept only when metadata indicates speech; the pipeline does
not download, watch, or transcribe videos.

The cleaner uses an OpenAI-compatible Chat Completions endpoint. For a local
example, install [Ollama](https://ollama.com/download) and pull Qwen3 1.7B:

```powershell
ollama pull qwen3:1.7b
```

Qwen3 1.7B is available under the Apache 2.0 license and is about 1.4 GB to
download. The smaller model should be faster on modest hardware, though
extraction quality may be lower and response time still depends on the system.
The cleaner reads `LLM_API_URL` and `LLM_MODEL` from the repository root `.env`
file. Invalid LLM responses and request errors are reported and left
unprocessed for a later retry, without stopping the rest of the batch.


## YouTube Pipeline