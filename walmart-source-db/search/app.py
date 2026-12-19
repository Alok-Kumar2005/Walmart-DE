"""Web chatbot:  streamlit run search/app.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import streamlit as st

from search.nl_to_sql import NLSearch

st.set_page_config(page_title="Walmart SQL Chatbot", page_icon="🛒")
st.title("🛒 Walmart SQL Chatbot")
st.caption("Ask questions in plain English. Powered by Groq + LangChain over Postgres.")


@st.cache_resource(show_spinner="Reading database schema...")
def get_engine() -> NLSearch:
    return NLSearch()


try:
    engine = get_engine()
except Exception as e:
    st.error(str(e))
    st.stop()

if "history" not in st.session_state:
    st.session_state.history = []

for item in st.session_state.history:
    with st.chat_message(item["role"]):
        st.markdown(item["content"])
        if item.get("sql"):
            with st.expander("Generated SQL"):
                st.code(item["sql"], language="sql")
        if item.get("data") is not None:
            st.dataframe(item["data"], use_container_width=True)

if question := st.chat_input("e.g. Which 5 stores had the highest total weekly sales?"):
    st.session_state.history.append({"role": "user", "content": question})
    with st.chat_message("user"):
        st.markdown(question)

    with st.chat_message("assistant"):
        with st.spinner("Thinking..."):
            res = engine.ask(question)
        if res.error:
            st.error(res.error)
            st.session_state.history.append({"role": "assistant", "content": f"Error: {res.error}"})
        else:
            st.markdown(res.answer)
            with st.expander("Generated SQL"):
                st.code(res.sql, language="sql")
            st.dataframe(res.data, use_container_width=True)
            st.session_state.history.append(
                {"role": "assistant", "content": res.answer, "sql": res.sql, "data": res.data}
            )
