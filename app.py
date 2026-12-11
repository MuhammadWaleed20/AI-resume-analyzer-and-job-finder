"""Streamlit Web UI for Multi-Portal CV-to-Jobs Aggregator & Matcher."""

from __future__ import annotations

import pandas as pd
import streamlit as st
from dotenv import load_dotenv

from src.analyzer import analyze_resume
from src.portals.manager import fetch_from_portals, get_all_portals
from src.resume_parser import extract_text_from_bytes
from src.scorer import score_jobs

load_dotenv()

st.set_page_config(page_title="Multi-Portal CV-to-Jobs", page_icon="🌐", layout="wide")
st.title("🌐 Multi-Portal CV-to-Jobs Aggregator")
st.caption("Upload your CV → Extract skills, level & location → Fetch & rank live jobs across 8 top portals concurrently.")

all_portals = get_all_portals()

with st.sidebar:
    st.header("1. Select Portals")
    selected_portals: list[str] = []
    for key, portal in all_portals.items():
        if st.checkbox(f"{portal.label} ({portal.category})", value=True, key=f"p_{key}"):
            selected_portals.append(key)

    st.divider()
    st.header("2. Search Settings")
    date_posted = st.selectbox("Date Posted (LinkedIn)", ["24h", "week", "month"], index=1)
    work_type = st.selectbox("Work Type", ["", "remote", "hybrid", "onsite"], format_func=lambda x: x or "Any")
    limit_per_portal = st.slider("Max Jobs per Portal", min_value=5, max_value=25, value=10, step=5)
    include_details = st.checkbox("Fetch LinkedIn Full Descriptions", value=True)
    use_llm = st.checkbox("Use Gemini/OpenAI if key in .env", value=True)

uploaded = st.file_uploader("Upload your CV / Resume", type=["pdf", "docx", "txt"])

if uploaded is not None:
    try:
        raw_text = extract_text_from_bytes(uploaded.getvalue(), uploaded.name)
    except Exception as exc:
        st.error(f"Could not read file: {exc}")
        st.stop()

    with st.spinner("Analyzing resume..."):
        profile = analyze_resume(raw_text, use_llm=use_llm)

    st.subheader("1. Extracted Resume Profile")
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Experience Level", profile.experience_level.title())
    c2.metric("Est. Experience", f"{profile.years_experience} yrs")
    c3.metric("Skills Found", len(profile.skills))
    c4.metric("Active Portals", len(selected_portals))

    col1, col2 = st.columns(2)
    with col1:
        location_input = st.text_input("Target Location (editable)", value=profile.location)
        levels = ["internship", "entry", "associate", "mid", "director", "executive"]
        level_input = st.selectbox("Experience Level", levels, index=levels.index(profile.experience_level) if profile.experience_level in levels else 1)
    with col2:
        queries_text = st.text_area("Search Queries (one per line)", value="\n".join(profile.search_queries), height=105)

    st.markdown("**Detected Skills:** " + (", ".join(f"`{s}`" for s in profile.skills) or "_None detected_"))

    if st.button("🚀 Fetch & Match Jobs Across All Selected Portals", type="primary", use_container_width=True):
        if not selected_portals:
            st.warning("Select at least one portal in the sidebar.")
            st.stop()

        profile.location = location_input.strip()
        profile.experience_level = level_input
        profile.search_queries = [q.strip() for q in queries_text.splitlines() if q.strip()]

        status_box = st.status(f"Querying {len(selected_portals)} portals concurrently...", expanded=True)
        jobs, counts = fetch_from_portals(
            profile=profile,
            portal_names=selected_portals,
            limit_per_portal=limit_per_portal,
            date_posted=date_posted,
            work_type=work_type,
            include_details=include_details,
            progress_cb=lambda msg: status_box.write(msg),
        )
        ranked = score_jobs(profile, jobs)
        status_box.update(label=f"Done! Found {len(ranked)} unique jobs across {len(selected_portals)} portals.", state="complete")
        st.session_state["ranked_jobs"] = ranked
        st.session_state["portal_counts"] = counts

if "ranked_jobs" in st.session_state:
    ranked = st.session_state["ranked_jobs"]
    counts = st.session_state.get("portal_counts", {})

    st.subheader(f"2. Unified Ranked Results ({len(ranked)} Unique Jobs)")
    if counts:
        st.caption("Per-portal raw hits: " + " | ".join(f"**{k}**: {v}" for k, v in counts.items()))

    if not ranked:
        st.info("No jobs returned. Try broadening your location or enabling more portals.")
    else:
        f1, f2 = st.columns([2, 1])
        min_score = f1.slider("Minimum Match Score (%)", 0, 100, 40, 5)
        sources = sorted({m.job.source for m in ranked})
        source_filter = f2.multiselect("Filter by Portal", sources, default=sources)

        filtered = [m for m in ranked if m.match_score >= min_score and m.job.source in source_filter]
        df = pd.DataFrame([m.to_flat_dict() for m in filtered])

        st.download_button(
            "⬇️ Download All Matched Jobs (CSV)",
            data=df.to_csv(index=False).encode("utf-8-sig"),
            file_name="multi_portal_matched_jobs.csv",
            mime="text/csv",
        )

        st.dataframe(
            df[["match_score", "source", "title", "company", "location", "work_type", "matched_skills", "missing_skills", "url"]],
            use_container_width=True,
            column_config={
                "match_score": st.column_config.ProgressColumn("Match %", min_value=0, max_value=100, format="%d%%"),
                "url": st.column_config.LinkColumn("Apply", display_text="Open Job"),
            },
            hide_index=True,
        )
