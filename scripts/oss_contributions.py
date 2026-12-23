"""Refresh public pull requests in repositories owned by others."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import urllib.request
from xml.sax.saxutils import escape


USER = 'BrenoFariasdaSilva'
README = Path(__file__).resolve().parents[1] / 'README.md'
CARD_RELATIVE = 'assets/oss-contributions.svg'
CARD = README.parent / CARD_RELATIVE
START = '<!-- OSS-CONTRIBUTIONS:START -->'
END = '<!-- OSS-CONTRIBUTIONS:END -->'
QUERY = '''query($login: String!, $after: String) {
  user(login: $login) {
    pullRequests(first: 100, after: $after, states: [MERGED, OPEN, CLOSED]) {
      pageInfo { hasNextPage endCursor }
      nodes {
        state
        isDraft
        number
        url
        author { login }
        repository { nameWithOwner url isPrivate stargazerCount owner { login } }
      }
    }
  }
}'''


def graphql(query, variables, token):
    request = urllib.request.Request(
        'https://api.github.com/graphql',
        data=json.dumps({'query': query, 'variables': variables}).encode(),
        headers={'Authorization': 'Bearer ' + token,
                 'Accept': 'application/vnd.github+json',
                 'Content-Type': 'application/json',
                 'User-Agent': 'profile-oss-contributions'},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        result = json.load(response)
    if result.get('errors') or not isinstance(result.get('data'), dict):
        raise ValueError('GitHub GraphQL request failed: ' + str(result.get('errors', 'missing data')))
    return result['data']


def repositories(token, user=USER, fetch=graphql):
    counts = {}
    cursor = None
    seen = set()
    seen_prs = set()
    while True:
        connection = fetch(QUERY, {'login': user, 'after': cursor}, token)['user']['pullRequests']
        for pr in connection['nodes']:
            repo = pr['repository']
            if (not pr['author'] or pr['author']['login'].casefold() != user.casefold()
                    or repo is None or repo['isPrivate']
                    or repo['owner']['login'].casefold() == user.casefold()):
                continue
            name = repo['nameWithOwner']
            if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', name):
                raise ValueError('Unexpected repository name: ' + name)
            if not isinstance(repo['stargazerCount'], int) or repo['stargazerCount'] < 0:
                raise ValueError('Invalid star count for ' + name)
            key = name.casefold()
            state = pr['state']
            number = pr['number']
            if state not in ('MERGED', 'OPEN', 'CLOSED') or type(number) is not int or number < 1:
                raise ValueError('Invalid pull request metadata')
            if pr['url'].casefold() != f"https://github.com/{name}/pull/{number}".casefold():
                raise ValueError('Invalid pull request URL')
            if type(pr['isDraft']) is not bool:
                raise ValueError('Invalid draft status')
            if state == 'OPEN' and pr['isDraft']:
                state = 'DRAFT'
            identity = (key, number)
            if identity in seen_prs:
                continue
            seen_prs.add(identity)
            row = counts.setdefault(key, {'name': name, 'url': repo['url'],
                                          'stars': repo['stargazerCount'],
                                          'MERGED': {}, 'OPEN': {}, 'DRAFT': {}, 'CLOSED': {}})
            row[state][number] = pr['url']
        page = connection['pageInfo']
        if not page['hasNextPage']:
            break
        cursor = page['endCursor']
        if not cursor or cursor in seen:
            raise ValueError('GitHub returned an invalid pagination cursor')
        seen.add(cursor)
    return sorted(counts.values(), key=lambda repo: (-repo['stars'], repo['name'].casefold()))


STATES = ('MERGED', 'OPEN', 'DRAFT', 'CLOSED')


def contribution_totals(repos):
    return {
        state: sum(len(repo[state]) for repo in repos)
        for state in STATES
    }


STATUS_STYLE = {
    'MERGED': ('Merged', '#8957E5'),
    'OPEN': ('Open', '#3FB950'),
    'DRAFT': ('Draft', '#8B949E'),
    'CLOSED': ('Closed (unmerged)', '#F85149'),
}

CARD_WIDTH = 768
CARD_HEIGHT = 260
BAR_X = 16
BAR_Y = 87
BAR_WIDTH = 736
BAR_HEIGHT = 4


def summary_metrics(repos):
    totals = contribution_totals(repos)
    total = sum(totals.values())
    resolved = totals['MERGED'] + totals['CLOSED']

    return {
        'totals': totals,
        'total': total,
        'repositories': len(repos),
        'merge_rate': (
            f"{totals['MERGED'] / resolved:.1%}"
            if resolved else 'N/A'
        ),
    }


def render_summary(repos):
    metrics = summary_metrics(repos)
    totals = metrics['totals']

    pr_label = 'pull request' if metrics['total'] == 1 else 'pull requests'
    repo_label = 'repository' if metrics['repositories'] == 1 else 'repositories'
    alt = (
        f"OSS contributions: {metrics['total']:,} {pr_label}; "
        f"{metrics['repositories']:,} {repo_label}; "
        f"merge rate (resolved PRs): {metrics['merge_rate']}; "
        f"merged: {totals['MERGED']:,}; "
        f"open: {totals['OPEN']:,}; "
        f"draft: {totals['DRAFT']:,}; "
        f"closed unmerged: {totals['CLOSED']:,}."
    )

    return (
        '<p align="center">'
        f'<img src="{CARD_RELATIVE}" alt="{escape(alt, {chr(34): "&quot;"})}" />'
        '</p>'
    )


def render_summary_svg(repos):
    metrics = summary_metrics(repos)
    totals = metrics['totals']
    total = metrics['total']

    def text(x, y, value, size=14, color='#E6E6E6',
             weight=400, anchor='start', element_id=None):
        identifier = f' id="{element_id}"' if element_id else ''
        return (
            f'<text{identifier} x="{x}" y="{y}" '
            f'font-size="{size}" font-weight="{weight}" '
            f'fill="{color}" text-anchor="{anchor}">'
            f'{escape(str(value))}</text>'
        )

    description = (
        f"{total:,} pull requests across "
        f"{metrics['repositories']:,} repositories. "
        f"Merge rate among resolved pull requests: "
        f"{metrics['merge_rate']}. "
        + '; '.join(
            f"{STATUS_STYLE[state][0]}: {totals[state]:,}"
            for state in STATES
        )
        + '.'
    )

    lines = [
        '<svg xmlns="http://www.w3.org/2000/svg" '
        f'width="{CARD_WIDTH}" height="{CARD_HEIGHT}" '
        f'viewBox="0 0 {CARD_WIDTH} {CARD_HEIGHT}" '
        'role="img" aria-labelledby="title description">',
        '<title id="title">OSS contribution statistics</title>',
        f'<desc id="description">{escape(description)}</desc>',
        '<defs>',
        '<clipPath id="distribution-clip">',
        f'<rect x="{BAR_X}" y="{BAR_Y}" '
        f'width="{BAR_WIDTH}" height="{BAR_HEIGHT}" rx="2"/>',
        '</clipPath>',
        '</defs>',
        '<rect x="0.5" y="0.5" width="767" height="259" '
        'rx="15" fill="#1B1B1B" stroke="#3D3D3D"/>',
        '<g font-family="Arial, Helvetica, sans-serif">',
    ]

    headline_metrics = [
        (16, 'Total PRs', f"{total:,}", 'total-prs'),
        (
            264,
            'Repositories',
            f"{metrics['repositories']:,}",
            'repositories',
        ),
        (
            512,
            'Merge rate',
            metrics['merge_rate'],
            'merge-rate',
        ),
    ]

    for x, label, value, identifier in headline_metrics:
        lines.append(
            text(x, 30, label, 14, '#C9C9C9')
        )
        lines.append(
            text(x, 68, value, 24, '#E6E6E6', 700,
                 element_id=identifier)
        )

    # A neutral track remains visible for an empty dataset.
    lines.append(
        f'<rect x="{BAR_X}" y="{BAR_Y}" '
        f'width="{BAR_WIDTH}" height="{BAR_HEIGHT}" '
        'rx="2" fill="#3D3D3D"/>'
    )

    lines.append(
        '<g id="distribution" clip-path="url(#distribution-clip)">'
    )

    if total:
        cumulative = 0

        for state in STATES:
            count = totals[state]

            if not count:
                continue

            left = BAR_X + BAR_WIDTH * cumulative / total
            cumulative += count
            right = BAR_X + BAR_WIDTH * cumulative / total

            lines.append(
                f'<rect id="bar-{state.lower()}" '
                f'x="{left:.6f}" y="{BAR_Y}" '
                f'width="{right - left:.6f}" '
                f'height="{BAR_HEIGHT}" '
                f'fill="{STATUS_STYLE[state][1]}"/>'
            )

    lines.append('</g>')

    for index, state in enumerate(STATES):
        label, color = STATUS_STYLE[state]
        count = totals[state]
        percentage = count / total if total else 0.0
        y = 117 + index * 38

        lines.append(
            f'<circle cx="21" cy="{y - 5}" '
            f'r="5" fill="{color}"/>'
        )

        lines.append(
            text(34, y, label, 15)
        )

        lines.append(
            text(
                706, y, f"{count:,}", 15,
                '#E6E6E6', 700, 'end',
                f"count-{state.lower()}",
            )
        )

        lines.append(
            text(
                752, y, f"{percentage:.1%}", 13,
                '#C9C9C9', 400, 'end',
                f"percentage-{state.lower()}",
            )
        )

    lines.extend(['</g>', '</svg>'])

    return chr(10).join(lines) + chr(10)


def render(repos, updated_on=None):
    if updated_on is None:
        updated_on = datetime.now(timezone.utc).date()

    footer = f"*Last updated: {updated_on.isoformat()} (UTC)*"

    if not repos:
        return (chr(10) * 2).join([
            render_summary(repos),
            'No qualifying pull requests in public repositories owned by others.',
            footer,
        ])

    lines = [
        '| Repository | Stars | Merged PRs | Open PRs | Draft PRs | Closed (Unmerged) PRs |',
        '| --- | ---: | --- | --- | --- | --- |',
    ]

    for repo in repos:
        cells = []

        for state in STATES:
            links = ', '.join(
                f"[#{number}]({url})"
                for number, url in sorted(repo[state].items())
            )

            cells.append(
                f"**{len(repo[state]):,}**: {links}"
                if links else chr(8212)
            )

        lines.append(
            f"| [{repo['name']}]({repo['url']}) | {repo['stars']:,} | "
            + ' | '.join(cells) + ' |'
        )

    totals = contribution_totals(repos)
    total_cells = ' | '.join(
        f"**{totals[state]:,}**" for state in STATES
    )

    lines.append(f"| **Total** | {chr(8212)} | {total_cells} |")

    return (chr(10) * 2).join([
        render_summary(repos),
        chr(10).join(lines),
        footer,
    ])


def update_readme(text, content):
    headings = list(re.finditer(r'(?m)^## (.+)\s*$', text))
    selected = [i for i, match in enumerate(headings) if match[1] == 'Selected projects']
    if len(selected) != 1 or selected[0] + 1 == len(headings):
        raise ValueError('Selected projects is missing, duplicated, or has no clear end boundary')
    if text.count(START) != text.count(END) or text.count(START) > 1:
        raise ValueError('Duplicate or malformed OSS contribution markers')
    if text.count(START):
        pattern = r'(?m)^## OSS Contributions\n\n' + re.escape(START) + r'\n[\s\S]*?^' + re.escape(END) + r'\n\n'
        match = re.search(pattern, text)
        if not match or text.count('## OSS Contributions') != 1:
            raise ValueError('Malformed OSS contributions section')
        text = text[:match.start()] + text[match.end():]
    elif any(match[1] == 'OSS Contributions' for match in headings):
        raise ValueError('Unmarked OSS contributions section')
    headings = list(re.finditer(r'(?m)^## (.+)\s*$', text))
    selected_index = next(i for i, match in enumerate(headings) if match[1] == 'Selected projects')
    boundary = headings[selected_index + 1].start()
    if not text[:boundary].endswith('\n\n'):
        raise ValueError('Ambiguous Selected projects boundary')
    section = f'## OSS Contributions\n\n{START}\n{content}\n{END}\n\n'
    return text[:boundary] + section + text[boundary:]


def main():
    token = os.environ['GH_TOKEN']
    current = README.read_text(encoding='utf-8')
    # Validate the placement before fetching; only write after every API page succeeds.
    update_readme(current, '')
    repos = repositories(token)
    updated = update_readme(current, render(repos))
    svg = render_summary_svg(repos)

    # Generate both outputs before writing either one.
    # The workflow publishes both files in the same commit.
    CARD.parent.mkdir(parents=True, exist_ok=True)

    if not CARD.exists() or CARD.read_text(encoding='utf-8') != svg:
        CARD.write_text(svg, encoding='utf-8')

    if updated != current:
        README.write_text(updated, encoding='utf-8')


if __name__ == '__main__':
    main()
