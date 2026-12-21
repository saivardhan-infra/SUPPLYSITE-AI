# Suplicit AI

## Frontend

The React + Vite frontend lives in `frontend/` and uses the existing FastAPI API.
Node.js 20.19+ or 22.12+ is required by Vite 7.

```powershell
cd frontend
npm ci
Copy-Item .env.example .env
npm run dev
```

By default, the frontend calls `http://127.0.0.1:8000`. Set
`VITE_API_BASE_URL` in the frontend `.env` file to point at another API URL.
The backend allows the local Vite origin `http://localhost:5173` by default.
For another frontend origin, set `FRONTEND_ORIGIN` in the backend process
environment to one explicit HTTP(S) origin; wildcard origins are rejected.

In another PowerShell terminal, start the API from the project root using the
repository's existing backend environment and configuration:

```powershell
cd backend
uvicorn app.main:app --reload
```

Run frontend checks with:

```powershell
cd frontend
npm test
npm run build
```

The UI displays live records returned by the API; it does not include demo data.
Workflow discounts, quantities, and currency are caller-supplied assumptions.