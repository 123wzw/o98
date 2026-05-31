#!/usr/bin/env python3
import click
import json
import os
import sys
from typing import Optional

from code_analyzer.database import init_db
from code_analyzer.analysis_service import get_analysis_service

init_db()


def print_risk_level(level: str):
    colors = {
        "low": "green",
        "medium": "yellow",
        "high": "red",
        "critical": "bright_red"
    }
    color = colors.get(level, "white")
    click.secho(f"[{level.upper()}]", fg=color, bold=True, nl=False)


def _print_result_text(result: dict):
    click.echo("\n" + "=" * 70)
    click.secho("CODE IMPACT ANALYSIS REPORT", bold=True)
    click.echo("=" * 70)

    click.echo(f"\nCommit: {result['commit']['hash'][:8]}")
    click.echo(f"Branch: {result['commit']['branch']}")
    click.echo(f"Author: {result['commit']['author']}")
    msg = result['commit']['message']
    click.echo(f"Message: {msg[:80]}{'...' if len(msg) > 80 else ''}")

    click.echo("\nOverall Risk: ", nl=False)
    print_risk_level(result['risk_level'])
    click.echo(f" (score: {result.get('risk_score', '?')})")
    click.echo(f"Summary: {result['summary']}")

    if result.get('chain_analysis', {}).get('merged_with_previous'):
        click.echo("\n" + "-" * 40)
        click.secho("CHAIN ANALYSIS (Merged with previous)", fg="bright_red", bold=True)
        chain = result['chain_analysis']
        for detail in chain.get('chain_details', []):
            click.echo(f"  → {detail}")
        if chain.get('chain_impacted_modules'):
            click.echo("  Chain-impacted modules:")
            for ci in chain['chain_impacted_modules']:
                click.echo(f"    [{ci['risk_level'].upper()}] {ci['file_path']}")
                click.echo(f"      {ci['reason']}")
        click.echo(f"  Risk boost: +{chain.get('risk_boost', 0)}")
        click.echo("-" * 40)

    click.echo("\nChanged Files:")
    for cf in result['changed_files']:
        funcs = ", ".join(cf['changed_functions']) if cf['changed_functions'] else "none"
        click.echo(f"  • {cf['file_path']} ({cf['language']})")
        if cf['changed_functions']:
            click.echo(f"    Functions: {funcs}")

    if result['impacted_modules']:
        click.echo("\nImpacted Modules:")
        for im in result['impacted_modules']:
            click.echo("  ", nl=False)
            print_risk_level(im['risk_level'])
            click.echo(f" {im['file_path']}")
            click.echo(f"    Reason: {im['reason']}")
            if im['impacted_functions']:
                click.echo(f"    Functions: {', '.join(im['impacted_functions'])}")

    click.echo("\n" + "=" * 70 + "\n")

    if result['risk_level'] in ['high', 'critical']:
        click.secho("WARNING: High risk changes detected!", fg="red", bold=True)
        click.echo("Please review the impacted modules before merging.\n")


@click.group()
def cli():
    """Code Impact Analyzer - Static code analysis with LLM-powered impact assessment"""
    pass


@cli.command()
@click.argument("repo_path", type=click.Path(exists=True, file_okay=False))
@click.option("--commit", "-c", help="Commit hash to analyze (default: HEAD)")
@click.option("--no-llm", is_flag=True, help="Disable LLM analysis (use quick analysis only)")
@click.option("--output", "-o", type=click.Choice(["text", "json"]), default="text", help="Output format")
def analyze(repo_path: str, commit: Optional[str], no_llm: bool, output: str):
    """Analyze a Git commit for impact"""
    try:
        service = get_analysis_service()

        if not commit:
            import pygit2
            repo = pygit2.Repository(repo_path)
            commit = str(repo.head.target)

        with click.progressbar(length=1, label="Analyzing commit...") as bar:
            result = service.analyze_commit(repo_path, commit, not no_llm)
            bar.update(1)

        if output == "json":
            click.echo(json.dumps(result, indent=2))
        else:
            _print_result_text(result)

    except Exception as e:
        click.secho(f"Error: {e}", fg="red", err=True)
        sys.exit(1)


@cli.command()
@click.option("--repo", help="Filter by repository path")
@click.option("--limit", "-n", default=20, help="Number of results to show")
def history(repo: Optional[str], limit: int):
    """Show analysis history"""
    try:
        service = get_analysis_service()
        results = service.get_history(repo, limit)

        if not results:
            click.echo("No analysis history found.")
            return

        click.echo(f"\n{'ID':<5} {'Date':<20} {'Score':<6} {'Risk':<10} {'Chain':<6} {'Commit':<10} {'Summary'}")
        click.echo("-" * 100)

        for r in results:
            risk_color = {
                "low": "green", "medium": "yellow",
                "high": "red", "critical": "bright_red"
            }.get(r['risk_level'], "white")

            chain_mark = "Y" if r.get('chain_merged') else "-"
            click.echo(f"{r['id']:<5} {r['created_at'][:19]:<20} {r.get('risk_score', 0):<6} ", nl=False)
            click.secho(f"{r['risk_level']:<10}", fg=risk_color, nl=False)
            click.echo(f"{chain_mark:<6} {r['commit_hash'][:8]:<10} {r['summary'][:40]}...")

        click.echo()

    except Exception as e:
        click.secho(f"Error: {e}", fg="red", err=True)
        sys.exit(1)


@cli.command()
@click.argument("result_id", type=int)
@click.option("--output", "-o", type=click.Choice(["text", "json"]), default="text", help="Output format")
def show(result_id: int, output: str):
    """Show details of a specific analysis result"""
    try:
        service = get_analysis_service()
        result = service.get_result(result_id)

        if not result:
            click.secho(f"Result #{result_id} not found", fg="red", err=True)
            sys.exit(1)

        if output == "json":
            click.echo(json.dumps(result, indent=2))
        else:
            _print_result_text(result)

    except Exception as e:
        click.secho(f"Error: {e}", fg="red", err=True)
        sys.exit(1)


@cli.command()
@click.argument("analysis_id", type=int)
@click.option("--depth", "-d", default=5, help="Max chain depth to trace")
def chain(analysis_id: int, depth: int):
    """Show the change chain from a specific analysis result"""
    try:
        service = get_analysis_service()
        chain_data = service.get_chain(analysis_id, depth)

        if not chain_data:
            click.echo("No chain found.")
            return

        click.echo(f"\nChange Chain (from analysis #{analysis_id}):")
        click.echo("=" * 70)

        for i, item in enumerate(chain_data):
            risk_color = {
                "low": "green", "medium": "yellow",
                "high": "red", "critical": "bright_red"
            }.get(item['risk_level'], "white")

            prefix = "  " * i + ("└─ " if i > 0 else "")
            click.echo(f"{prefix}#{item['id']} ", nl=False)
            click.secho(f"[{item['risk_level'].upper()}]", fg=risk_color, nl=False)
            click.echo(f" commit:{item['commit_hash']} score:{item['risk_score']}", nl=False)
            if item['chain_merged']:
                click.secho(" [CHAIN]", fg="bright_red", nl=False)
            click.echo()

        click.echo()

    except Exception as e:
        click.secho(f"Error: {e}", fg="red", err=True)
        sys.exit(1)


@cli.command()
@click.argument("repo_path", type=click.Path(exists=True, file_okay=False))
@click.option("--output", "-o", default=None, help="Output image path (default: ./risk_trend.png)")
@click.option("--limit", "-n", default=30, help="Number of commits to include")
def trend(repo_path: str, output: Optional[str], limit: int):
    """Generate risk score trend chart"""
    try:
        service = get_analysis_service()
        trend_data = service.get_trend_data(repo_path, limit)

        if not trend_data:
            click.secho("No analysis data found for this repository.", fg="yellow")
            return

        from code_analyzer.trend_chart import generate_trend_chart
        chart_path = generate_trend_chart(trend_data, output, repo_path)

        click.secho(f"Trend chart saved to: {chart_path}", fg="green")

    except ImportError:
        click.secho("matplotlib is required. Install it with: pip install matplotlib", fg="red", err=True)
        sys.exit(1)
    except Exception as e:
        click.secho(f"Error: {e}", fg="red", err=True)
        sys.exit(1)


@cli.command()
@click.option("--host", default="0.0.0.0", help="Host to bind to")
@click.option("--port", default=8000, help="Port to listen on")
def server(host: str, port: int):
    """Start the FastAPI server"""
    import uvicorn
    click.echo(f"Starting server on http://{host}:{port}")
    click.echo(f"API docs: http://{host}:{port}/docs")
    uvicorn.run("main:app", host=host, port=port, reload=False)


@cli.command()
@click.argument("repo_path", type=click.Path(exists=True, file_okay=False))
def install_hook(repo_path: str):
    """Install the pre-commit hook in a Git repository"""
    import shutil

    hook_dest = os.path.join(repo_path, ".git", "hooks", "pre-commit")
    hook_src = os.path.join(os.path.dirname(__file__), "hooks", "pre-commit")

    if not os.path.exists(hook_src):
        click.secho(f"Hook script not found at {hook_src}", fg="red", err=True)
        sys.exit(1)

    shutil.copy2(hook_src, hook_dest)
    os.chmod(hook_dest, 0o755)

    click.secho("Pre-commit hook installed successfully", fg="green")
    click.echo(f"Location: {hook_dest}")


if __name__ == "__main__":
    cli()
