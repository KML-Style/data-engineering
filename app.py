import os
import pandas as pd
import psycopg2
import streamlit as st
from dotenv import load_dotenv

load_dotenv()

st.set_page_config(
    page_title="Football Banality Index",
    page_icon="⚽",
    layout="wide",
)

st.title("⚽ Football Banality Index — Analytics Dashboard")
st.caption("INSA Lyon — Data Engineering Project (Airflow • MongoDB • PostgreSQL • dbt)")


@st.cache_resource
def get_conn():
    conn = psycopg2.connect(
        host=os.getenv("STREAMLIT_DW_HOST", "localhost"),
        port=int(os.getenv("STREAMLIT_DW_PORT", "5433")),
        dbname=os.getenv("DW_DB", "football_dw"),
        user=os.getenv("DW_USER", "dw_user"),
        password=os.getenv("DW_PASSWORD", "dw_password"),
    )
    conn.autocommit = True
    return conn


@st.cache_data(ttl=60)
def query_df(sql, params=None):
    return pd.read_sql(sql, get_conn(), params=params)


def render_production_dashboard():
    st.sidebar.header("Paramètres d'analyse")
    threshold = st.sidebar.slider(
        "Seuil de banalité (Q1)",
        min_value=0.0000,
        max_value=0.0200,
        value=0.0010,
        step=0.0005,
        format="%.4f",
    )
    min_decl = st.sidebar.number_input(
        "Minimum de déclarations (Clubs / Médias)",
        min_value=1,
        max_value=20,
        value=1,
    )
    if st.sidebar.button("🔄 Rafraîchir les données"):
        st.cache_data.clear()
        st.rerun()

    kpi = query_df("""
        SELECT
            COUNT(id) AS total_declarations,
            ROUND(AVG(banality_index)::NUMERIC, 4) AS avg_bi,
            ROUND(AVG(total_words)::NUMERIC, 0) AS avg_words,
            COALESCE(SUM(total_expressions), 0) AS total_cliches
        FROM gold.fact_declaration;
    """)

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Déclarations analysées", int(kpi["total_declarations"][0]))
    c2.metric("Banality Index moyen", f"{float(kpi['avg_bi'][0] or 0):.4f}")
    c3.metric("Mots moyens / interview", int(kpi["avg_words"][0] or 0))
    c4.metric("Total clichés détectés", int(kpi["total_cliches"][0]))
    st.caption(
        "Gold officiel : détection déterministe par lexique. "
        "L’IA reste expérimentale et n’alimente pas ces indicateurs."
    )
    st.divider()

    col1, col2 = st.columns(2)
    with col1:
        st.subheader("Top 5 des expressions clichées (Q2)")
        df_cliches = query_df("""
            SELECT c.expression, SUM(dc.occurrences)::INT AS occurrences
            FROM gold.dim_cliche c
            JOIN gold.association_declaration_cliche dc ON c.id = dc.cliche_id
            JOIN gold.fact_declaration f ON f.id = dc.declaration_id
            GROUP BY c.id, c.expression
            ORDER BY occurrences DESC
            LIMIT 5;
        """)
        if not df_cliches.empty:
            df_cliches["occurrences"] = df_cliches["occurrences"].astype(int)
            st.bar_chart(df_cliches, x="expression", y="occurrences", horizontal=True)
            st.dataframe(df_cliches, use_container_width=True, hide_index=True)
        else:
            st.info("Aucun cliché détecté pour le moment.")

    with col2:
        st.subheader("Banality Index par club (Q4)")
        df_clubs = query_df("""
            SELECT
                c.name AS club,
                COUNT(*)::INT AS nb_declarations,
                ROUND(AVG(f.banality_index)::NUMERIC, 4)::FLOAT AS avg_banality_index,
                ROUND(PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY f.banality_index)::NUMERIC, 4)::FLOAT AS median_banality
            FROM gold.dim_club c
            JOIN gold.fact_declaration f ON c.id = f.club_id
            GROUP BY c.id, c.name
            HAVING COUNT(*) >= %s
            ORDER BY median_banality DESC;
        """, params=(min_decl,))
        if not df_clubs.empty:
            st.bar_chart(df_clubs, x="club", y="avg_banality_index")
            st.dataframe(df_clubs, use_container_width=True, hide_index=True)
        else:
            st.info("Aucun club ne correspond au filtre.")

    st.divider()
    st.subheader("Impact du contexte du match sur la banalité (Q3)")
    q3_c1, q3_c2, q3_c3 = st.columns(3)
    with q3_c1:
        st.markdown("**Par résultat du match**")
        df_res = query_df("""
            SELECT
                g.result,
                ROUND(AVG(f.banality_index)::NUMERIC, 4)::FLOAT AS avg_banality_index,
                COUNT(*)::INT AS nb_declarations
            FROM gold.dim_game g
            JOIN gold.fact_declaration f ON g.id = f.game_id
            GROUP BY g.result
            ORDER BY avg_banality_index DESC;
        """)
        if not df_res.empty:
            st.bar_chart(df_res, x="result", y="avg_banality_index")
            st.dataframe(df_res, use_container_width=True, hide_index=True)
    with q3_c2:
        st.markdown("**Par moment d'interview**")
        df_type = query_df("""
            SELECT
                type,
                ROUND(AVG(banality_index)::NUMERIC, 4)::FLOAT AS avg_banality_index,
                COUNT(*)::INT AS nb_declarations
            FROM gold.fact_declaration
            GROUP BY type
            ORDER BY avg_banality_index DESC;
        """)
        if not df_type.empty:
            st.bar_chart(df_type, x="type", y="avg_banality_index")
            st.dataframe(df_type, use_container_width=True, hide_index=True)
    with q3_c3:
        st.markdown("**Par enjeu du match**")
        df_stakes = query_df("""
            SELECT
                g.stakes,
                ROUND(AVG(f.banality_index)::NUMERIC, 4)::FLOAT AS avg_banality_index,
                COUNT(*)::INT AS nb_declarations
            FROM gold.dim_game g
            JOIN gold.fact_declaration f ON g.id = f.game_id
            GROUP BY g.stakes
            ORDER BY avg_banality_index DESC;
        """)
        st.dataframe(df_stakes, use_container_width=True, hide_index=True)

    st.divider()
    col3, col4 = st.columns(2)
    with col3:
        st.subheader("Médias les plus originaux (Q5)")
        df_media = query_df("""
            SELECT
                m.name AS media,
                m.type,
                COUNT(*)::INT AS nb_declarations,
                ROUND(AVG(f.banality_index)::NUMERIC, 4)::FLOAT AS avg_banality_index,
                ROUND(PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY f.banality_index)::NUMERIC, 4)::FLOAT AS median_banality
            FROM gold.dim_media m
            JOIN gold.fact_declaration f ON m.id = f.media_id
            GROUP BY m.id, m.name, m.type
            HAVING COUNT(*) >= %s
            ORDER BY median_banality ASC;
        """, params=(min_decl,))
        if not df_media.empty:
            st.bar_chart(df_media, x="media", y="avg_banality_index")
            st.dataframe(df_media, use_container_width=True, hide_index=True)
    with col4:
        st.subheader(f"Locuteurs au-dessus du seuil {threshold:.4f} (Q1)")
        df_speakers = query_df("""
            SELECT
                p.firstname || ' ' || p.name AS speaker,
                p.position,
                COUNT(*)::INT AS nb_declarations,
                SUM(CASE WHEN f.banality_index >= %s THEN 1 ELSE 0 END)::INT AS nb_banal,
                ROUND(AVG(CASE WHEN f.banality_index >= %s THEN 1.0 ELSE 0.0 END), 4)::FLOAT AS ratio
            FROM gold.dim_person p
            JOIN gold.fact_declaration f ON p.id = f.person_id
            GROUP BY p.id, p.firstname, p.name, p.position
            ORDER BY ratio DESC;
        """, params=(threshold, threshold))
        st.dataframe(df_speakers, use_container_width=True, hide_index=True)
        st.caption("Note : `Unknown Unidentified Speaker` (id = -1) est utilisé par défaut en attendant l'agent IA de diarisation.")


def render_ai_benchmark():
    st.subheader("Benchmark : Lexique vs IA")
    st.caption(
        "L’IA détecte des expressions hors lexique (découverte de nouveaux clichés) "
        "et est comparée à la baseline, sans polluer les KPIs de production."
    )

    totals = query_df("""
        SELECT
            COALESCE(SUM(valid_count), 0) AS valid_count,
            COALESCE(SUM(invalid_quote_count), 0) AS invalid_quote_count,
            COALESCE(SUM(ai_novel_occurrences), 0) AS ai_novel_occurrences,
            CASE
                WHEN SUM(valid_count + invalid_quote_count) > 0
                THEN SUM(valid_count)::NUMERIC
                    / SUM(valid_count + invalid_quote_count)
            END AS verification_rate
        FROM silver.int_cliche_extraction_comparison;
    """)
    valid_count = int(totals["valid_count"][0])
    invalid_quote_count = int(totals["invalid_quote_count"][0])
    verification_rate = totals["verification_rate"][0]
    total_quotes = valid_count + invalid_quote_count
    rate_label = (
        f"{float(verification_rate):.1%}"
        if pd.notna(verification_rate)
        else "—"
    )

    metric_columns = st.columns(3)
    metric_columns[0].metric("Taux de citations vérifiables", rate_label)
    metric_columns[1].metric(
        "Clichés IA absents du lexique",
        int(totals["ai_novel_occurrences"][0]),
    )
    metric_columns[2].metric("Citations émises par l’IA", total_quotes)
    st.caption(
        f"{valid_count} citation(s) vérifiée(s), "
        f"{invalid_quote_count} citation(s) rejetée(s). "
        "Le taux est pondéré sur toutes les citations émises."
    )

    df_comparison = query_df("""
        SELECT
            video_id,
            lexical_occurrences,
            ai_occurrences,
            valid_count,
            invalid_quote_count,
            verification_rate,
            ai_novel_occurrences,
            ai_novel_expressions,
            model,
            extracted_at
        FROM silver.int_cliche_extraction_comparison
        WHERE model IS NOT NULL
        ORDER BY extracted_at DESC, video_id;
    """)
    if df_comparison.empty:
        st.info("Aucune extraction IA n'est disponible pour le moment.")
        return

    df_comparison["verification_rate"] = df_comparison[
        "verification_rate"
    ].map(lambda rate: "—" if pd.isna(rate) else f"{rate:.1%}")
    st.dataframe(
        df_comparison.rename(columns={
            "video_id": "Vidéo",
            "lexical_occurrences": "Occurrences lexique",
            "ai_occurrences": "Occurrences IA vérifiées",
            "valid_count": "Citations valides",
            "invalid_quote_count": "Citations rejetées",
            "verification_rate": "Taux vérifiable",
            "ai_novel_occurrences": "Occurrences hors lexique",
            "ai_novel_expressions": "Expressions hors lexique",
            "model": "Modèle",
            "extracted_at": "Date d'extraction",
        }),
        use_container_width=True,
        hide_index=True,
    )

    st.subheader("Expressions IA les plus souvent absentes du lexique")
    df_novel = query_df("""
        WITH lexicon AS (
            SELECT DISTINCT TRIM(REGEXP_REPLACE(
                LOWER(expression), '[[:space:][:punct:]]+', ' ', 'g'
            )) AS normalized_expression
            FROM silver.stg_cliches
        ),
        ai_normalized AS (
            SELECT
                video_id,
                expression,
                TRIM(REGEXP_REPLACE(
                    LOWER(expression), '[[:space:][:punct:]]+', ' ', 'g'
                )) AS normalized_expression
            FROM silver.int_ai_cliche_matches
        ),
        novel AS (
            SELECT ai.*
            FROM ai_normalized AS ai
            LEFT JOIN lexicon USING (normalized_expression)
            WHERE lexicon.normalized_expression IS NULL
        )
        SELECT
            MIN(expression) AS expression,
            COUNT(*)::INT AS occurrences,
            COUNT(DISTINCT video_id)::INT AS videos
        FROM novel
        GROUP BY normalized_expression
        ORDER BY occurrences DESC, expression
        LIMIT 10;
    """)
    if df_novel.empty:
        st.info("Aucune expression IA hors lexique détectée.")
    else:
        st.dataframe(
            df_novel.rename(columns={
                "expression": "Expression",
                "occurrences": "Occurrences",
                "videos": "Vidéos",
            }),
            use_container_width=True,
            hide_index=True,
        )


production_tab, benchmark_tab = st.tabs(
    ["Production — Lexique", "Benchmark : Lexique vs IA"]
)
with production_tab:
    render_production_dashboard()
with benchmark_tab:
    render_ai_benchmark()
