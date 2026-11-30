import time

if __package__:
    from .core import SILVER_DIR, save_bronze
    from .sources import SOURCES
    from .extractor import extract_article
else:
    from core import SILVER_DIR, save_bronze
    from sources import SOURCES
    from extractor import extract_article

def main(limit_per_source=None):
    seen = set()
    for source in SOURCES:
        try:
            articles = source.collect()
        except Exception as e:
            print(f"[{source.name}] collecte impossible : {e}")
            continue                     # avoid blocking by other sources
        save_bronze(source.name, articles)

        todo = [a for a in articles
                if a["id"] not in seen and not (SILVER_DIR / f"{a['id']}.json").exists()]
        seen.update(a["id"] for a in articles)
        if limit_per_source is not None:
            todo = todo[:limit_per_source]

        ok = 0
        for a in todo:
            ok += bool(extract_article(a, source.fetch_mode))
            time.sleep(0.5)
        print(f"[{source.name}] {len(articles)} trouvés, {ok}/{len(todo)} extraits")

if __name__ == "__main__":
    main()