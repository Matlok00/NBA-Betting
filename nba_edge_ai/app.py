from __future__ import annotations

import streamlit as st

from nba_edge_ai.db import (
    init_db, create_conversation, list_conversations, save_message,
    save_analysis_event, get_messages, counts, recent_learning,
)
from nba_edge_ai.llm import chat

st.set_page_config(page_title="NBA EDGE AI", page_icon="🏀", layout="wide")
init_db()

st.markdown("""
<style>
    .stApp { background: #0c0a14; }
    [data-testid="stSidebar"] { background: #12101d; }
    .block-container { max-width: 1180px; padding-top: 1.5rem; }
    .hero { padding: 1.1rem 1.3rem; border: 1px solid #34264d; border-radius: 16px;
            background: linear-gradient(120deg,#171126,#100e19); margin-bottom: 1rem; }
    .muted { color: #a9a2b8; font-size: .88rem; }
</style>
""", unsafe_allow_html=True)

if "conversation_id" not in st.session_state:
    existing = list_conversations(1)
    st.session_state.conversation_id = existing[0]["id"] if existing else create_conversation()

st.sidebar.title("🏀 NBA EDGE AI")
if st.sidebar.button("＋ Nowa rozmowa", use_container_width=True):
    st.session_state.conversation_id = create_conversation()
    st.rerun()

conversations = list_conversations()
for item in conversations:
    label = item["title"][:30] or f"Rozmowa {item['id']}"
    if st.sidebar.button(label, key=f"conv_{item['id']}", use_container_width=True):
        st.session_state.conversation_id = item["id"]
        st.rerun()

st.sidebar.divider()
st.sidebar.caption("Pamięć trwała · lokalny LLM · SQLite")
st.sidebar.caption("Model: " + __import__("os").getenv("NBA_EDGE_OLLAMA_MODEL", "qwen2.5:7b"))

st.markdown("""
<div class="hero">
  <h1 style="margin:0">NBA EDGE AI</h1>
  <div class="muted">Autonomiczny analityk NBA Player Props · Chat + pamięć + uczenie na wynikach</div>
</div>
""", unsafe_allow_html=True)

metric_data = counts()
cols = st.columns(5)
for col, label, key in zip(
    cols,
    ["Tury analiz", "Analizy strukt.", "Kandydaci", "Typy", "Wyniki"],
    ["analysis_events", "analyses", "candidates", "picks", "game_results"],
):
    col.metric(label, metric_data[key])

st.info(
    "Pamięć rozmów i pełnych odpowiedzi AI jest aktywna. Automatyczne źródła NBA, "
    "automatyczne rozliczanie wyników i trenowanie modeli ML są kolejnymi etapami — nie są jeszcze podłączone. "
    "Chat nie będzie udawał, że ma aktualne dane, których nie pobrał."
)

messages = get_messages(st.session_state.conversation_id)
for message in messages:
    with st.chat_message(message["role"]):
        st.markdown(message["content"])

prompt = st.chat_input("Zapytaj o NBA, zawodnika, matchup albo wcześniejszą analizę…")
if prompt:
    save_message(st.session_state.conversation_id, "user", prompt)
    with st.chat_message("user"):
        st.markdown(prompt)

    current_messages = get_messages(st.session_state.conversation_id)
    with st.chat_message("assistant"):
        with st.spinner("Analizuję pytanie i przeszukuję pamięć…"):
            answer = chat(current_messages)
        st.markdown(answer)
    save_message(st.session_state.conversation_id, "assistant", answer)
    save_analysis_event(
        st.session_state.conversation_id,
        user_request=prompt,
        assistant_response=answer,
        event_type="chat_analysis",
        source_status="NOT_CONNECTED",
    )
    st.rerun()

with st.expander("Ostatnie zapisane wnioski systemu"):
    observations = recent_learning()
    if not observations:
        st.caption("Brak wniosków — pojawią się po wdrożeniu analizy wyników i modułu uczenia.")
    else:
        for item in observations:
            st.markdown(f"**{item['category']}** · {item['confidence']}")
            st.write(item["observation"])
            if item["evidence"]:
                st.caption(item["evidence"])
