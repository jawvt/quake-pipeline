"""California quake dashboard.

Run locally:  streamlit run app/dashboard.py --server.address localhost
Hosted on Streamlit Community Cloud from this repo's main branch (see README).

Reads the quake_buffers table the hourly pipeline keeps up to date in Neon, using
DATABASE_URL from Streamlit secrets or .env. Read-only: it never changes the database.
"""

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pydeck as pdk
import streamlit as st
from sqlalchemy.exc import SQLAlchemyError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # so `app` and `pipeline` import

from app.data import (  # noqa: E402
    DISPLAY_TZ,
    FEED_MIN_MAG,
    MAG_CLASSES,
    NO_MAG,
    connect,
    dashboard_database_url,
    filter_quakes,
    load_quakes,
    local_time,
    map_rows,
)
from pipeline.config import database_url  # noqa: E402

ASSETS = Path(__file__).parent / "assets"
st.set_page_config(
    page_title="California quakes", page_icon=str(ASSETS / "favicon.png"), layout="wide"
)
st.logo(str(ASSETS / "logo.png"), size="large")

WINDOWS = {
    "Last 24 hours": timedelta(hours=24),
    "Last 7 days": timedelta(days=7),
    "Last 30 days": timedelta(days=30),
    "Everything loaded": None,
}
CALIFORNIA = pdk.ViewState(latitude=37.2, longitude=-119.4, zoom=4.7)


@st.cache_resource
def engine():
    url = database_address()
    if not url:
        st.error(
            "DATABASE_URL is not set. Locally, add Neon's address to .env (see .env.example); "
            "on Streamlit Community Cloud, add it to the app's Secrets."
        )
        st.stop()
    return connect(url)


def database_address() -> str | None:
    """Streamlit secrets first (how Community Cloud supplies it), else .env."""
    try:
        from_secrets = st.secrets.get("DATABASE_URL")
    except FileNotFoundError:  # no secrets.toml: running locally from .env
        from_secrets = None
    return database_url(from_secrets) if from_secrets else dashboard_database_url()


@st.cache_data(ttl=600, show_spinner="Loading quakes (Neon may take a few seconds to wake)…")
def quakes():
    return load_quakes(engine())


def ago(when: datetime) -> str:
    minutes = int((datetime.now(UTC) - when).total_seconds() // 60)
    if minutes < 60:
        return f"{minutes} min ago"
    if minutes < 48 * 60:
        return f"{minutes // 60} h ago"
    return f"{minutes // (24 * 60)} days ago"


# --- Filters -----------------------------------------------------------------
try:
    all_quakes = quakes()
except SQLAlchemyError as exc:
    print(f"Dashboard could not read quake_buffers: {exc}", file=sys.stderr)  # server log only
    st.error("Couldn't load the quakes from the database right now. Please try again in a minute.")
    st.stop()
with st.sidebar:
    st.header("Filters")
    window = st.selectbox("When", list(WINDOWS), index=1)
    min_mag = st.slider("Smallest magnitude", FEED_MIN_MAG, 7.0, FEED_MIN_MAG, step=0.1)
    reviewed_only = st.checkbox(
        "Reviewed only", help="Only quakes a USGS seismologist has checked, not automatic ones"
    )
    if st.button("Reload data"):
        quakes.clear()
        st.rerun()
    st.caption("Data is cached for 10 minutes; the pipeline adds new quakes every hour.")

since = datetime.now(UTC) - WINDOWS[window] if WINDOWS[window] else None
shown = filter_quakes(all_quakes, since=since, min_mag=min_mag, reviewed_only=reviewed_only)

# --- Header and headline numbers ------------------------------------------------
st.title("California earthquakes")
st.caption(
    "Magnitude 2.5+ quakes from the USGS feed inside California's legal boundary "
    "(including state waters), each with a 10 km circle around it. "
    f"Times are California time ({DISPLAY_TZ})."
)

c1, c2, c3, c4 = st.columns(4)
c1.metric("Quakes shown", f"{len(shown):,}")
if shown["mag"].notna().any():
    biggest = shown.loc[shown["mag"].idxmax()]
    c2.metric("Largest", f"M {biggest['mag']:.1f}")
    c2.caption(biggest["place"])
else:
    c2.metric("Largest", "—")
if len(shown):
    c3.metric("Most recent", ago(shown["time"].max()))
    c3.caption(shown.iloc[0]["place"])
else:
    c3.metric("Most recent", "—")
c4.metric("Data last changed", ago(all_quakes["last_changed"].max()) if len(all_quakes) else "—")
c4.caption("Last time the pipeline added or revised a quake")

if shown.empty:
    st.info("No quakes match these filters. Try a longer time window or a smaller magnitude.")
    st.stop()

# --- Map ---------------------------------------------------------------------------
layer = pdk.Layer(
    "PolygonLayer",
    data=map_rows(shown.iloc[::-1]),  # oldest first, so the newest circles draw on top
    get_polygon="polygon",
    get_fill_color="fill",
    get_line_color=[80, 80, 80, 200],
    line_width_min_pixels=1,
    pickable=True,
    auto_highlight=True,
)
st.pydeck_chart(
    pdk.Deck(
        layers=[layer],
        initial_view_state=CALIFORNIA,
        map_style="light",  # muted basemap, so the circles stand out
        tooltip={
            "html": "<b>M {mag_text}</b> · {place}<br/>{time_text}<br/>USGS status: {status}",
        },
    ),
    height=560,
)

swatch = (
    '<span style="display:inline-block;width:12px;height:12px;border:1px solid #505050;'
    'background:rgba({},{},{},{:.2f});margin:0 4px 0 12px;vertical-align:middle"></span>{}'
)
legend = "".join(
    swatch.format(*color[:3], color[3] / 255, label)
    for label, color in [(label, color) for _, label, color in reversed(MAG_CLASSES)] + [NO_MAG]
)
st.markdown(f"**Magnitude** {legend} · circles are 10 km in radius", unsafe_allow_html=True)

# --- Table -------------------------------------------------------------------------
table = shown.assign(when=local_time(shown["time"]))[
    ["when", "mag", "mag_type", "place", "status", "id", "url"]
]
st.dataframe(
    table,
    hide_index=True,
    width="stretch",
    column_config={
        "when": st.column_config.TextColumn("Time (California)"),
        "mag": st.column_config.NumberColumn("Magnitude", format="%.1f"),
        "mag_type": st.column_config.TextColumn("Scale"),
        "place": st.column_config.TextColumn("Place"),
        "status": st.column_config.TextColumn("USGS status"),
        "id": st.column_config.TextColumn("USGS id"),
        "url": st.column_config.LinkColumn("USGS page", display_text="Open"),
    },
)
st.caption("Source: USGS Earthquake Hazards Program feed, loaded hourly into PostGIS on Neon.")
