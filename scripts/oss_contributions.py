"""Refresh public pull requests in repositories owned by others."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import urllib.request


USER = 'BrenoFariasdaSilva'
README = Path(__file__).resolve().parents[1] / 'README.md'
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


def render_summary(repos):
    totals = contribution_totals(repos)
    total = sum(totals.values())
    resolved = totals['MERGED'] + totals['CLOSED']
    rate = (
        f"{totals['MERGED'] / resolved:.1%}"
        if resolved else "N/A"
    )

    pr_label = 'pull request' if total == 1 else 'pull requests'
    repo_label = 'repository' if len(repos) == 1 else 'repositories'

    lines = [
        f"**{total:,} {pr_label} across {len(repos):,} {repo_label}**",
        "",
        f"- :purple_circle: Merged: **{totals['MERGED']:,}**",
        f"- :green_circle: Open: **{totals['OPEN']:,}**",
        f"- :white_circle: Draft: **{totals['DRAFT']:,}**",
        f"- :red_circle: Closed (unmerged): **{totals['CLOSED']:,}**",
        f"- Merge rate (resolved PRs): **{rate}**",
    ]
    return chr(10).join(lines)


def render(repos, updated_on=None):
    if updated_on is None:
        updated_on = datetime.now(timezone.utc).date()

    footer = f"*Last updated: {updated_on.isoformat()} (UTC)*"

    if not repos:
        return (chr(10) * 2).join([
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
    updated = update_readme(current, render(repositories(token)))
    if updated != current:
        README.write_text(updated, encoding='utf-8')


if __name__ == '__main__':
    main()
