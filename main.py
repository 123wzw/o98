import os
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from typing import Optional
from pydantic import BaseModel

from code_analyzer.database import init_db
from code_analyzer.analysis_service import get_analysis_service

app = FastAPI(
    title="Code Impact Analyzer API",
    description="Static code analysis with LLM-powered impact assessment and change chain analysis",
    version="0.2.0"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

init_db()


class AnalyzeRequest(BaseModel):
    repo_path: str
    commit_hash: Optional[str] = None
    use_llm: bool = True


@app.get("/")
async def root():
    return {
        "name": "Code Impact Analyzer API",
        "version": "0.2.0",
        "endpoints": {
            "GET /analyze": "Analyze a commit",
            "GET /history": "Get analysis history",
            "GET /results/{id}": "Get specific analysis result",
            "GET /chain/{id}": "Get change chain from an analysis",
            "GET /trend": "Get risk trend data",
            "GET /trend/chart": "Get risk trend chart image",
        }
    }


@app.get("/analyze")
async def analyze_commit(
    repo_path: str = Query(..., description="Path to the Git repository"),
    commit_hash: Optional[str] = Query(None, description="Commit hash to analyze (default: HEAD)"),
    use_llm: bool = Query(True, description="Use LLM for analysis")
):
    try:
        service = get_analysis_service()
        if not commit_hash:
            import pygit2
            repo = pygit2.Repository(repo_path)
            commit_hash = str(repo.head.target)
        result = service.analyze_commit(repo_path, commit_hash, use_llm)
        return {"success": True, "data": result}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/analyze")
async def analyze_commit_post(request: AnalyzeRequest):
    try:
        service = get_analysis_service()
        if not request.commit_hash:
            import pygit2
            repo = pygit2.Repository(request.repo_path)
            commit_hash = str(repo.head.target)
        else:
            commit_hash = request.commit_hash
        result = service.analyze_commit(request.repo_path, commit_hash, request.use_llm)
        return {"success": True, "data": result}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/history")
async def get_history(
    repo_path: Optional[str] = Query(None, description="Filter by repository path"),
    limit: int = Query(20, description="Maximum number of results")
):
    try:
        service = get_analysis_service()
        results = service.get_history(repo_path, limit)
        return {"success": True, "data": results}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/results/{result_id}")
async def get_result(result_id: int):
    try:
        service = get_analysis_service()
        result = service.get_result(result_id)
        if not result:
            raise HTTPException(status_code=404, detail="Result not found")
        return {"success": True, "data": result}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/chain/{analysis_id}")
async def get_chain(
    analysis_id: int,
    depth: int = Query(5, description="Max chain depth to trace")
):
    try:
        service = get_analysis_service()
        chain_data = service.get_chain(analysis_id, depth)
        return {"success": True, "data": chain_data}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/trend")
async def get_trend(
    repo_path: str = Query(..., description="Repository path"),
    limit: int = Query(30, description="Number of commits to include")
):
    try:
        service = get_analysis_service()
        trend_data = service.get_trend_data(repo_path, limit)
        return {"success": True, "data": trend_data}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/trend/chart")
async def get_trend_chart(
    repo_path: str = Query(..., description="Repository path"),
    limit: int = Query(30, description="Number of commits to include")
):
    try:
        service = get_analysis_service()
        trend_data = service.get_trend_data(repo_path, limit)
        if not trend_data:
            raise HTTPException(status_code=404, detail="No analysis data found")

        from code_analyzer.trend_chart import generate_trend_chart
        chart_path = generate_trend_chart(trend_data, repo_path=repo_path)

        return FileResponse(chart_path, media_type="image/png", filename="risk_trend.png")
    except HTTPException:
        raise
    except ImportError:
        raise HTTPException(status_code=500, detail="matplotlib not installed")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
