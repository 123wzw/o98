import os
from typing import List, Optional
from datetime import datetime


def generate_trend_chart(
    trend_data: List[dict],
    output_path: Optional[str] = None,
    repo_path: str = ""
) -> str:
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import matplotlib.dates as mdates

    if not trend_data:
        raise ValueError("No trend data available")

    dates = []
    scores = []
    risk_labels = []
    chain_markers = []

    for item in trend_data:
        try:
            dt = datetime.fromisoformat(item['created_at'])
        except:
            dt = datetime.now()
        dates.append(dt)
        scores.append(item.get('risk_score', 0))
        risk_labels.append(item.get('risk_level', 'low'))
        chain_markers.append(item.get('chain_merged', 0))

    color_map = {
        'low': '#4CAF50',
        'medium': '#FF9800',
        'high': '#f44336',
        'critical': '#9C27B0'
    }

    fig, ax = plt.subplots(figsize=(14, 6))

    for i in range(len(scores)):
        color = color_map.get(risk_labels[i], '#999999')
        ax.plot(dates[i], scores[i], 'o', color=color, markersize=10, zorder=5)
        if chain_markers[i]:
            ax.plot(dates[i], scores[i], 's', color='none', markersize=18,
                    markeredgecolor='#FF5722', markeredgewidth=2.5, zorder=6)

    if len(dates) > 1:
        ax.plot(dates, scores, '-', color='#78909C', linewidth=1.5, alpha=0.6, zorder=3)

    ax.fill_between(dates, scores, alpha=0.15, color='#f44336', zorder=2)

    ax.set_ylim(-0.2, 4.5)
    ax.set_yticks([0, 1, 2, 3, 4])
    ax.set_yticklabels(['', 'LOW', 'MEDIUM', 'HIGH', 'CRITICAL'], fontsize=10)

    ax.xaxis.set_major_formatter(mdates.DateFormatter('%m-%d %H:%M'))
    if len(dates) > 5:
        ax.xaxis.set_major_locator(mdates.AutoDateLocator())
    plt.xticks(rotation=45, ha='right', fontsize=8)

    for i, item in enumerate(trend_data):
        commit = item.get('commit_hash', '?')[:8]
        ax.annotate(
            commit,
            (dates[i], scores[i]),
            textcoords="offset points",
            xytext=(0, 12),
            ha='center',
            fontsize=7,
            color='#555555'
        )

    from matplotlib.lines import Line2D
    legend_elements = [
        Line2D([0], [0], marker='o', color='w', markerfacecolor='#4CAF50', markersize=8, label='Low'),
        Line2D([0], [0], marker='o', color='w', markerfacecolor='#FF9800', markersize=8, label='Medium'),
        Line2D([0], [0], marker='o', color='w', markerfacecolor='#f44336', markersize=8, label='High'),
        Line2D([0], [0], marker='o', color='w', markerfacecolor='#9C27B0', markersize=8, label='Critical'),
        Line2D([0], [0], marker='s', color='w', markerfacecolor='none',
               markeredgecolor='#FF5722', markeredgewidth=2, markersize=10, label='Chain Merged'),
    ]
    ax.legend(handles=legend_elements, loc='upper left', fontsize=9)

    title = 'Risk Score Trend'
    if repo_path:
        title += f' - {os.path.basename(repo_path)}'
    ax.set_title(title, fontsize=14, fontweight='bold')
    ax.set_xlabel('Commit Time', fontsize=11)
    ax.set_ylabel('Risk Level', fontsize=11)

    ax.grid(True, alpha=0.3, linestyle='--')
    fig.tight_layout()

    if not output_path:
        output_path = os.path.join(os.path.dirname(__file__), '..', 'risk_trend.png')
    output_path = os.path.abspath(output_path)

    fig.savefig(output_path, dpi=150, bbox_inches='tight')
    plt.close(fig)

    return output_path
