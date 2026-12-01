from fastapi import FastAPI, File, Request, UploadFile, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse
from pathlib import Path
from analysis import analyze
from clusterflow_cli import DEMO_SACCT, check_script, fix_first, html_report, plan_fix_script
from pydantic import BaseModel

# Constants
FRONTEND = Path(__file__).resolve().parent.parent / "frontend" / "index.html"
MAX_BYTES = 10 * 1024 * 1024
# JSON bodies (/api/analyze-text etc.) escape tabs, quotes and newlines, so allow twice the text limit; anything
# bigger is refused before the JSON is parsed (the text inside is still checked against MAX_BYTES).
# Bodies sent without a Content-Length (chunked) are only checked after parsing.
MAX_JSON_BODY = 2 * MAX_BYTES
JSON_ENDPOINTS = ("/api/analyze-text", "/api/report-html", "/api/fix-script")

# Create FastAPI app
app = FastAPI(title="ClusterFlow", version="0.2.0")


@app.middleware("http")
async def limit_json_body(request: Request, call_next):
    if request.method == "POST" and request.url.path in JSON_ENDPOINTS:
        try:
            size = int(request.headers.get("content-length", "0"))
        except ValueError:
            size = 0
        if size > MAX_JSON_BODY:
            return JSONResponse({"detail": "File is larger than 10 MB."}, status_code=413)
    return await call_next(request)


def _utf8(text: str, what: str = "The text") -> bytes:
    """str -> UTF-8 bytes; a lone surrogate ('\\ud800' in the JSON) cannot be encoded: 400, not a server error."""
    try:
        return text.encode("utf-8")
    except UnicodeEncodeError:
        raise HTTPException(400, "%s contains an invalid character (a lone UTF-16 surrogate)." % what)

@app.get("/api/health")
async def health():
    return {"status": "ok"}

@app.get("/api/example")
async def example():
    return PlainTextResponse(DEMO_SACCT)

@app.get("/")
async def read_root():
    from fastapi.responses import FileResponse
    return FileResponse(FRONTEND, media_type="text/html")

async def _run(raw: bytes) -> dict:
    # Check file size
    if len(raw) > MAX_BYTES:
        raise HTTPException(413, "File is larger than 10 MB.")
    
    # Check for empty or whitespace-only files
    if not raw or not raw.strip():
        raise HTTPException(400, "The file is empty.")
    
    # Check for null bytes or invalid UTF-8
    if b"\x00" in raw:
        raise HTTPException(400, "This does not look like a text sacct export.")
    
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeError:
        raise HTTPException(400, "This does not look like a text sacct export.")
    
    # Call analysis
    try:
        result = analyze(text)
    except ValueError as error:
        raise HTTPException(400, str(error))
    
    result["fix_first"] = [line.strip() for line in fix_first(result["jobs"])]
    return result

@app.post("/api/analyze")
async def analyze_file(file: UploadFile = File(...)):
    # Read at most MAX_BYTES + 1 bytes to check size
    content = await file.read(MAX_BYTES + 1)
    
    # Check if file is too large
    if len(content) > MAX_BYTES:
        raise HTTPException(413, "File is larger than 10 MB.")
    
    return await _run(content)

class TextIn(BaseModel):
    text: str

@app.post("/api/analyze-text")
async def analyze_text(request: TextIn):
    return await _run(_utf8(request.text))


@app.post("/api/report-html")
async def report_html(request: TextIn):
    result = await _run(_utf8(request.text))
    return HTMLResponse(html_report(result, 10))


class FixScriptIn(BaseModel):
    text: str                      # sacct export with the job's past runs
    script: str                    # the job script to right-size
    filename: str = "job.sh"       # used for the job name when the script has no --job-name
    user: str = ""                 # whose runs to use when several users share the job name


@app.post("/api/fix-script")
async def fix_script_api(request: FixScriptIn):
    """Right-size a job script from its past runs: the same plan as the CLI's --fix-script, as JSON."""
    if len(_utf8(request.script, "The job script")) > 1024 * 1024:
        raise HTTPException(413, "The job script is larger than 1 MB.")
    if not request.script.strip():
        raise HTTPException(400, "The job script is empty.")
    result = await _run(_utf8(request.text))
    name = request.filename.replace("\\", "/").rsplit("/", 1)[-1] or "job.sh"
    return plan_fix_script(result, request.script, name, request.user or None)


class CheckScriptIn(BaseModel):
    script: str                    # the job script to check before submitting it
    text: str = ""                 # optional sacct export: adds checks against the job name's past runs
    filename: str = "job.sh"       # used for the job name when the script has no --job-name
    user: str = ""                 # whose runs to use when several users share the job name


@app.post("/api/check-script")
async def check_script_api(request: CheckScriptIn):
    """Pre-submission checks of a job script, as the CLI's --check-script (no file system here, so log folders
    are not checked). Returns {"findings": [{severity, line, message}], "counts": {...}, "history": bool}."""
    if len(request.script.encode("utf-8")) > 1024 * 1024:
        raise HTTPException(413, "The job script is larger than 1 MB.")
    if not request.script.strip():
        raise HTTPException(400, "The job script is empty.")
    result = await _run(request.text.encode("utf-8")) if request.text.strip() else None
    name = request.filename.replace("\\", "/").rsplit("/", 1)[-1] or "job.sh"
    findings = check_script(request.script, result, name, request.user or None)
    counts = {s: sum(1 for f in findings if f["severity"] == s) for s in ("error", "warning", "info")}
    return {"findings": findings, "counts": counts, "history": result is not None}

