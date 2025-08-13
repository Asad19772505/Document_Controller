import os
import sys
import pandas as pd
import streamlit as st
from datetime import datetime
from docctrl.agent import DocumentAgent

st.set_page_config(page_title="Document Controller Agent", layout="wide")

@st.cache_resource
def load_agent(cfg_path: str):
    return DocumentAgent(cfg_path)

def file_download_bytes(path, label):
    with open(path, "rb") as f:
        data = f.read()
    st.download_button(label=label, data=data, file_name=os.path.basename(path))

st.title("📂 Document Controller Agent")
st.caption("Organize → Index → Retrieve. With IMAP ingestion, one-click refile, and auditor export.")

with st.sidebar:
    st.header("Settings")
    cfg_path = st.text_input("Config path", value="config.yaml")
    if st.button("Reload Agent"):
        st.cache_resource.clear()
    agent = load_agent(cfg_path)

tab_ingest, tab_search, tab_index, tab_logs, tab_imap, tab_audit = st.tabs([
    "Ingest & Organize", "Search & Refile", "Rebuild Index", "Logs", "IMAP Ingestion", "Auditor Export"
])

with tab_ingest:
    st.subheader("Upload & Archive")
    up_files = st.file_uploader("Upload documents", accept_multiple_files=True,
                                type=["pdf","docx","doc","xlsx","xls","csv","txt","eml","png","jpg","jpeg"])
    c1, c2, c3, c4 = st.columns([2,1,1,1])
    project = c2.text_input("Project (optional)", "")
    counterparty = c3.text_input("Counterparty (optional)", "")
    doctype_override = c4.text_input("Doctype override (optional)", "")
    if st.button("Process Uploads", type="primary") and up_files:
        tmpdir = "./_incoming"
        os.makedirs(tmpdir, exist_ok=True)
        ok, fail = 0, 0
        for uf in up_files:
            sp = os.path.join(tmpdir, uf.name)
            with open(sp, "wb") as f:
                f.write(uf.getbuffer())
            try:
                agent.organize_and_index(sp, project or None, counterparty or None, doctype_override or None)
                ok += 1
            except Exception as e:
                st.error(f"Failed: {uf.name} -> {e}")
                fail += 1
        st.success(f"Ingestion complete. OK={ok}, Failed={fail}.")

with tab_search:
    st.subheader("Search Index")
    q = st.text_input("Query (FTS5 syntax, e.g., invoice AND 2025)", "")
    f1, f2, f3 = st.columns(3)
    f_doctype = f1.text_input("Filter: Doctype", "")
    f_project = f2.text_input("Filter: Project", "")
    f_year = f3.text_input("Filter: Year", "")
    limit = st.slider("Max results", 5, 200, 50)
    run = st.button("Search")
    if run and q.strip():
        filters = {}
        if f_doctype: filters["doctype"] = f_doctype
        if f_project: filters["project"] = f_project
        if f_year: filters["year"] = int(f_year)
        rows = agent.search(q, filters, limit)
        if rows:
            df = pd.DataFrame(rows, columns=["id","path","filename","doctype","project","counterparty","date","year","month","day","version","size_bytes"])
            st.dataframe(df, use_container_width=True, hide_index=True)
            st.markdown("---")
            st.subheader("Re-file (one-click)")
            c1, c2, c3, c4, c5 = st.columns(5)
            sel_id = c1.number_input("Doc ID", min_value=1, step=1)
            new_doctype = c2.text_input("New Doctype", "")
            new_project = c3.text_input("New Project", "")
            new_counterparty = c4.text_input("New Counterparty", "")
            new_date = c5.text_input("New Date (YYYYMMDD)", "")
            if st.button("Re-file Now"):
                try:
                    res = agent.refile(int(sel_id),
                                       doctype=new_doctype or None,
                                       project=new_project or None,
                                       counterparty=new_counterparty or None,
                                       date_yyyymmdd=new_date or None)
                    st.success(f"Refiled: {res.get('from')} → {res.get('to')}")
                except Exception as e:
                    st.error(f"Refile failed: {e}")
        else:
            st.info("No matches found. Try a different query.")

with tab_index:
    st.subheader("Bulk Index Existing Folder")
    folder = st.text_input("Folder to scan (recursive)", "./_incoming")
    if st.button("Scan & Index Folder"):
        added = agent.build_index_from_folder(folder)
        st.success(f"Processed {added} files from {folder}")

with tab_logs:
    st.subheader("Operations Log")
    try:
        import pandas as pd
        df = pd.read_csv("index/ops_log.csv")
        st.dataframe(df.tail(500), use_container_width=True, hide_index=True)
    except Exception:
        st.info("No log yet. Ingest files to generate one.")

with tab_imap:
    st.subheader("Pull from IMAP (Inbox / Invoices / Contracts…)")
    c1, c2, c3 = st.columns([2,1,1])
    host = c1.text_input("IMAP Host", value=st.secrets.get("imap", {}).get("host", "imap.yourmail.com"))
    port = c2.number_input("Port", min_value=1, value=int(st.secrets.get("imap", {}).get("port", 993)))
    use_ssl = c3.checkbox("Use SSL", value=bool(st.secrets.get("imap", {}).get("ssl", True)))
    user = st.text_input("Username", value=st.secrets.get("imap", {}).get("username",""))
    pw = st.text_input("Password", type="password", value=st.secrets.get("imap", {}).get("password",""))
    mboxes = st.text_input("Mailboxes (comma separated)", value=st.secrets.get("imap", {}).get("mailboxes","INBOX, Invoices, Contracts"))
    since = st.text_input("Since (YYYY-MM-DD, optional)", value="")
    limit = st.slider("Max messages per mailbox", 10, 500, 200)
    st.caption("Folder rules (config.yaml → imap.folder_rules) set default project/doctype per mailbox.")
    if st.button("Ingest from IMAP", type="primary"):
        try:
            mailbox_list = [m.strip() for m in mboxes.split(",") if m.strip()]
            saved = agent.ingest_imap(host, user, pw, mailbox_list, port=int(port), ssl=use_ssl, since=(since or None), limit=int(limit))
            st.success(f"Saved & indexed {saved} email items/attachments.")
        except Exception as e:
            st.error(f"IMAP error: {e}")

with tab_audit:
    st.subheader("Export Index to Excel (Auditor Pack)")
    if st.button("Export Now"):
        try:
            out = agent.export_index_excel()
            file_download_bytes(out, "Download documents_export.xlsx")
            st.success("Export generated.")
        except Exception as e:
            st.error(f"Export failed: {e}")
