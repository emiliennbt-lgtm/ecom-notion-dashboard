# E‑com Dashboard (Notion → Streamlit)

## Setup

1. Create a Notion integration at https://www.notion.so/my-integrations and copy the secret (starts with `secret_`).
2. Share your Notion database with that integration (Full access).
3. Deploy this project on Streamlit Community Cloud (or run locally):
   - Add these secrets in Streamlit:
     - NOTION_API_KEY = secret_xxx
     - NOTION_DATABASE_ID = your_database_id (32 characters, no dashes)
   - `streamlit run streamlit_app.py`

The app auto-detects your columns even if the headers are in French (e.g., "CA", "∑ COUT", "∑ Frais P", etc.).
You can force exact mappings by editing the `PREFERRED_FIELD_NAMES` dict in the code.
