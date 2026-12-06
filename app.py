import re
from collections import Counter

import folium
import pandas as pd
import requests
import streamlit as st
from streamlit_folium import st_folium

st.set_page_config(page_title="Names on the Frontier", layout="wide")

BOOKS = {
    "Hooker - Himalayan Journals (1854)": 6478,
    "Younghusband - India and Tibet (1910)": 48996,
    "Candler - The Unveiling of Lhasa (1905)": 33359,
}

# ---------- 1. Get the book text (same idea as the word-cloud app) ----------
@st.cache_data(show_spinner=False)
def fetch_gutenberg(book_id):
    urls = [
        f"https://www.gutenberg.org/cache/epub/{book_id}/pg{book_id}.txt",
        f"https://gutenberg.pglaf.org/cache/epub/{book_id}/pg{book_id}.txt",
        f"https://www.gutenberg.org/files/{book_id}/{book_id}-0.txt",
    ]
    for u in urls:
        try:
            r = requests.get(u, timeout=30)
        except requests.RequestException:
            continue
        if r.status_code == 200:
            r.encoding = "utf-8"
            return r.text
    raise ValueError(f"Could not download book {book_id}")


def strip_boilerplate(text):
    start = re.search(r"\*\*\* ?START OF (THE|THIS) PROJECT GUTENBERG EBOOK.*?\*\*\*", text, re.S)
    if start:
        text = text[start.end():]
    end = re.search(r"\*\*\* ?END OF (THE|THIS) PROJECT GUTENBERG EBOOK", text)
    if end:
        text = text[:end.start()]
    return re.sub(r"\s+", " ", text)  # put the whole book on one line


# ---------- 2. Load your place-name list ----------
@st.cache_data
def load_gazetteer():
    df = pd.read_csv("gazetteer.csv").fillna("")
    df["spellings"] = df["colonial_spellings"].str.split("|")
    return df


def name_pattern(spelling):
    # \b = word edge, so "Lachen" does not match inside another word
    return re.compile(r"\b" + re.escape(spelling) + r"\b")


def count_mentions(text, spellings):
    return sum(len(name_pattern(s).findall(text)) for s in spellings)


def contexts(text, spellings, width=160, limit=10):
    found = []
    for s in spellings:
        for m in name_pattern(s).finditer(text):
            a, b = max(0, m.start() - width), min(len(text), m.end() + width)
            snippet = text[a:m.start()] + f"**{m.group()}**" + text[m.end():b]
            found.append((m.start(), "…" + snippet + "…"))
    return [s for _, s in sorted(found)][:limit]


# ---------- 3. Sidebar ----------
st.sidebar.title("Names on the Frontier")
book_title = st.sidebar.selectbox("Choose a book", list(BOOKS.keys()))
uploaded = st.sidebar.file_uploader("…or upload your own .txt file", type="txt")
hide_zero = st.sidebar.checkbox("Hide places the book never mentions", value=True)

try:
    if uploaded is not None:
        text = strip_boilerplate(uploaded.read().decode("utf-8", errors="ignore"))
        book_title = uploaded.name
    else:
        with st.spinner("Downloading the book…"):
            text = strip_boilerplate(fetch_gutenberg(BOOKS[book_title]))
except ValueError:
    st.error("Project Gutenberg could not be reached. Try again later, or upload the .txt file in the sidebar.")
    st.stop()

gaz = load_gazetteer()
gaz["mentions"] = gaz["spellings"].apply(lambda sp: count_mentions(text, sp))
shown = gaz[gaz["mentions"] > 0] if hide_zero else gaz

# ---------- 4. Header ----------
st.title("Names on the Frontier")
st.caption(
    f"How **{book_title}** names places in the Eastern Himalaya, and what they are called today. "
    "Bigger circles = more mentions. Marker positions are approximate; no borders are drawn."
)

tab_map, tab_table, tab_read, tab_find = st.tabs(
    ["Map", "Name table", "Read in context", "Find new names"]
)

# ---------- 5. Map ----------
with tab_map:
    m = folium.Map(location=[27.3, 89.5], zoom_start=7, tiles=None)
    folium.TileLayer(
        tiles="https://server.arcgisonline.com/ArcGIS/rest/services/World_Shaded_Relief/MapServer/tile/{z}/{y}/{x}",
        attr="Tiles &copy; Esri", name="Shaded relief", max_zoom=13,
    ).add_to(m)
    for _, row in shown.iterrows():
        popup = (
            f"<b>{' / '.join(row['spellings'])}</b> (in the book)<br>"
            f"Today: <b>{row['modern_name']}</b><br>"
            f"Local name: {row['local_name'] or '<i>not yet added</i>'}<br>"
            f"Mentions: {row['mentions']}<br><small>{row['note']}</small>"
        )
        folium.CircleMarker(
            location=[row["lat"], row["lon"]],
            radius=4 + min(row["mentions"], 100) ** 0.5 * 2,
                        color="#1f4e9c" if row["type"] == "pass" else "#8b0000",
            fill=True, fill_opacity=0.6,
            tooltip=f"{row['spellings'][0]} → {row['modern_name']} ({row['mentions']})",
            popup=folium.Popup(popup, max_width=280),
        ).add_to(m)
    st_folium(m, height=580, use_container_width=True, returned_objects=[])

# ---------- 6. Table ----------
with tab_table:
    search = st.text_input("Search any name (old or new)")
    table = shown[["colonial_spellings", "modern_name", "local_name", "type",
                   "region_today", "mentions", "certainty"]]
    if search:
        mask = table.apply(lambda r: search.lower() in " ".join(map(str, r)).lower(), axis=1)
        table = table[mask]
    st.dataframe(table.sort_values("mentions", ascending=False), hide_index=True,
                 width="stretch")

# ---------- 7. Read a name in context ----------
with tab_read:
    options = shown.sort_values("mentions", ascending=False)
    if options.empty:
        st.info("None of your places appear in this book.")
    else:
        pick = st.selectbox("Choose a place", options["modern_name"].tolist())
        row = options[options["modern_name"] == pick].iloc[0]
        st.markdown(f"**{' / '.join(row['spellings'])}** → today **{row['modern_name']}** "
                    f"· {row['mentions']} mentions")
        for snip in contexts(text, row["spellings"]):
            st.markdown(f"> {snip}")

# ---------- 8. Discover names you have not listed yet ----------
with tab_find:
    st.write("Capitalised words that sit next to geography words like *pass*, *river* "
             "or *valley*. Add the real place names to gazetteer.csv.")
    geo = r"(?:pass|river|valley|village|monastery|lake|peak|range|ridge|bazaar|bazar)"
    before = re.findall(r"\b([A-Z][a-z\-]{2,})\s+" + geo + r"\b", text)
    after = re.findall(r"\b" + geo + r"\s+of\s+([A-Z][a-z\-]{2,})\b", text)
    known = {s for sp in gaz["spellings"] for s in sp}
    noise = {"The", "This", "That", "Upper", "Lower", "Great", "Little", "Snowy", "Main"}
    candidates = Counter(w for w in before + after if w not in known and w not in noise)
    st.dataframe(pd.DataFrame(candidates.most_common(40), columns=["Possible place", "Times seen"]),
                 hide_index=True)
