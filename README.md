# A Retrieval-Augmented Generation Framework for Intelligent Question Answering in Academic Document Collections

A web app that answers questions from uploaded PDF and DOCX files and shows the page each answer came from.

## How it works

```mermaid
flowchart LR
    A[PDF / DOCX] --> B[Text per page<br/>PyMuPDF, python-docx]
    B --> C[Chunks<br/>750 characters, 150 overlap]
    C --> D[Vectors, 768 numbers<br/>gemini-embedding-2]
    D --> E[(Supabase<br/>pgvector + Storage)]
    Q[Question] --> R[Complete follow-ups<br/>last 4 messages]
    R --> S[Hybrid search<br/>meaning + words, merged with RRF]
    E --> S
    S --> G[Gemini answer from the 6 best chunks]
    G --> H[Remove false citations] --> I[Answer with sources]
```

- **Hybrid search.** Vector search finds the same meaning in other words. Full-text search finds exact terms. Reciprocal Rank Fusion merges both lists: score = 1/(60 + rank) summed over the lists.
- **Checked citations.** The model cites source numbers. The backend removes any number that was not given to it, and shows only the sources the answer cites.
- **"Not found" answers.** The model is told to say so when the documents do not contain the answer.

| Part | Technology |
|---|---|
| Frontend | Next.js 15, React 19, TypeScript, Tailwind CSS (Vercel) |
| Backend | Python, FastAPI (Render) |
| Database and files | Supabase: PostgreSQL with pgvector, Storage |
| AI | Google Gemini: `gemini-3.5-flash-lite`, `gemini-embedding-2` |

## Known limits

- There are no accounts. A long random session id in the browser keeps documents apart, so anyone who gets that id can read them.
- Similarity is not a probability, and a citation does not prove that a sentence is correct. Check the source.
- DOCX files do not store page numbers, so they are cited by "part" (about one page). Scanned PDFs are refused.
- On the free Gemini plan, Google may use the submitted text to improve its products. Do not upload private documents.

## Deploy

1. **Supabase.** Create a project. Open **SQL Editor**, paste all of `backend/supabase_schema.sql` and press **Run**. It also creates the private file bucket. Run it again after an update; it keeps your data.
2. **Render.** Choose **New > Blueprint** and this repository. Enter `GEMINI_API_KEY`, `SUPABASE_URL` and `SUPABASE_KEY`. The last one must be the secret `service_role` key, not the `anon` key.
3. **Vercel.** Import this repository with **Root Directory** `frontend`. Add `NEXT_PUBLIC_BACKEND_URL` with the Render address, then deploy.

All variables are listed in `.env.example`. The API is documented at `/docs` on the backend.

## Tests

`cd backend && pytest` runs the main flow, the session isolation and the text splitting. Gemini and the database are replaced by stand-ins.
