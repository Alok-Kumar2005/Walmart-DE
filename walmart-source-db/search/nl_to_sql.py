"""Natural-language search over Postgres using LangChain + Groq.

Flow:  question -> LLM writes SQL -> safety checks -> run (read-only) -> LLM summarises.
"""
from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_groq import ChatGroq
from sqlalchemy import create_engine, inspect, text

import config

MAX_ROWS = 200

SQL_SYSTEM_PROMPT = """You are a senior PostgreSQL analyst.
Write ONE read-only SQL query that answers the user's question.

Rules:
- Use only the tables and columns in the schema below. Never invent columns.
- Always schema-qualify and double-quote table names exactly as shown, e.g. "{schema}"."table".
- Only SELECT (or WITH ... SELECT). No INSERT/UPDATE/DELETE/DDL.
- Tables relate through columns with the same name (e.g. customer_id, product_id, order_id, store_id, employee_id);
  use those for JOINs, and use the keys listed in the schema when present.
- For text matching use ILIKE. Prefer aggregates (SUM, AVG, COUNT) with GROUP BY for "total/average/top" questions.
- Return ONLY the raw SQL. No markdown fences, no explanation.

Database schema:
{context}
"""

FIX_SYSTEM_PROMPT = """You are a senior PostgreSQL analyst. The query below failed.
Return a corrected, read-only SQL query. Return ONLY raw SQL, no markdown.

Database schema:
{context}
"""

ANSWER_SYSTEM_PROMPT = """You are a data analyst. Answer the user's question in 1-4 clear sentences
using ONLY the query result provided. If the result is empty, say no matching data was found.
Do not mention SQL unless asked."""

_FORBIDDEN = re.compile(
    r"\b(insert|update|delete|drop|alter|truncate|create|grant|revoke|copy|merge|call|vacuum)\b",
    re.IGNORECASE,
)


class UnsafeSQLError(ValueError):
    pass


def clean_sql(raw: str) -> str:
    """Strip markdown fences / stray text the LLM may add."""
    sql = raw.strip()
    sql = re.sub(r"^```(?:sql)?\s*", "", sql, flags=re.IGNORECASE)
    sql = re.sub(r"\s*```$", "", sql)
    return sql.strip().rstrip(";").strip()


def validate_sql(sql: str) -> str:
    """Reject anything that is not a single read-only SELECT."""
    no_literals = re.sub(r"'(?:[^']|'')*'", "''", sql)  # ignore words inside string literals
    if ";" in no_literals:
        raise UnsafeSQLError("Only a single SQL statement is allowed.")
    if not re.match(r"^\s*(select|with)\b", no_literals, re.IGNORECASE):
        raise UnsafeSQLError("Only SELECT queries are allowed.")
    if _FORBIDDEN.search(no_literals):
        raise UnsafeSQLError("Query contains a forbidden keyword.")
    return sql


def build_schema_context(engine, schema: str, sample_rows: int = 3) -> str:
    insp = inspect(engine)
    tables = sorted(insp.get_table_names(schema=schema))
    if not tables:
        raise RuntimeError(
            f"No tables found in schema '{schema}'. Run `python scripts/load_data.py` first."
        )
    parts = []
    for t in tables:
        cols = ", ".join(f'"{c["name"]}" {c["type"]}' for c in insp.get_columns(t, schema=schema))
        pk = insp.get_pk_constraint(t, schema=schema).get("constrained_columns") or []
        fks = [
            f'{fk["constrained_columns"]} -> {fk["referred_table"]}{fk["referred_columns"]}'
            for fk in insp.get_foreign_keys(t, schema=schema)
        ]
        sample = pd.read_sql(text(f'SELECT * FROM "{schema}"."{t}" LIMIT {sample_rows}'), engine)
        block = f'Table "{schema}"."{t}"\nColumns: {cols}'
        if pk:
            block += f"\nPrimary key: {pk}"
        if fks:
            block += "\nForeign keys: " + "; ".join(fks)
        block += f"\nSample rows:\n{sample.to_string(index=False, max_colwidth=30)}"
        parts.append(block)
    return "\n\n".join(parts)


@dataclass
class SearchResult:
    question: str
    sql: str = ""
    data: pd.DataFrame = field(default_factory=pd.DataFrame)
    answer: str = ""
    error: str = ""


class NLSearch:
    def __init__(self) -> None:
        if not config.GROQ_API_KEY:
            raise RuntimeError("GROQ_API_KEY is missing. Add it to your .env file.")

        # Read-only session + timeout = safety net even if the LLM misbehaves.
        self.engine = create_engine(
            config.db_url(),
            connect_args={"options": "-c default_transaction_read_only=on -c statement_timeout=15000"},
        )
        self.schema = config.POSTGRES_SCHEMA
        self.context = build_schema_context(self.engine, self.schema)

        llm = ChatGroq(model=config.GROQ_MODEL, temperature=0, api_key=config.GROQ_API_KEY)
        parser = StrOutputParser()

        self.sql_chain = (
            ChatKit.sql_prompt() | llm | parser
        )
        self.fix_chain = ChatKit.fix_prompt() | llm | parser
        self.answer_chain = ChatKit.answer_prompt() | llm | parser

    def _run(self, sql: str) -> pd.DataFrame:
        validate_sql(sql)
        wrapped = f"SELECT * FROM ({sql}) AS q LIMIT {MAX_ROWS}"
        with self.engine.connect() as conn:
            return pd.read_sql(text(wrapped), conn)

    def ask(self, question: str, summarize: bool = True) -> SearchResult:
        result = SearchResult(question=question)
        try:
            sql = clean_sql(self.sql_chain.invoke(
                {"schema": self.schema, "context": self.context, "question": question}
            ))
            try:
                df = self._run(sql)
            except Exception as first_err:  # one self-repair attempt
                sql = clean_sql(self.fix_chain.invoke({
                    "context": self.context,
                    "question": f"Question: {question}\nFailed SQL: {sql}\nError: {first_err}",
                }))
                df = self._run(sql)

            result.sql, result.data = sql, df
            if summarize:
                result.answer = self.answer_chain.invoke({
                    "question": question,
                    "result": df.head(30).to_string(index=False) if not df.empty else "(no rows)",
                })
        except Exception as e:
            result.error = str(e)
        return result


class ChatKit:
    """Prompt builders (kept separate so the class above stays readable)."""

    @staticmethod
    def sql_prompt() -> ChatPromptTemplate:
        return ChatPromptTemplate.from_messages(
            [("system", SQL_SYSTEM_PROMPT), ("human", "{question}")]
        )

    @staticmethod
    def fix_prompt() -> ChatPromptTemplate:
        return ChatPromptTemplate.from_messages(
            [("system", FIX_SYSTEM_PROMPT), ("human", "{question}")]
        )

    @staticmethod
    def answer_prompt() -> ChatPromptTemplate:
        return ChatPromptTemplate.from_messages(
            [("system", ANSWER_SYSTEM_PROMPT),
             ("human", "Question: {question}\n\nQuery result:\n{result}")]
        )
