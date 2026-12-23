import importlib.util
from pathlib import Path
import unittest


spec = importlib.util.spec_from_file_location('oss', Path(__file__).parents[1] / 'scripts' / 'oss_contributions.py')
oss = importlib.util.module_from_spec(spec)
spec.loader.exec_module(oss)


def pr(name, stars, owner='other', author=oss.USER, private=False, state='MERGED', number=1, draft=False):
    return {'state': state, 'isDraft': draft, 'number': number, 'url': f'https://github.com/{name}/pull/{number}', 'author': {'login': author}, 'repository':
            {'nameWithOwner': name, 'url': 'https://github.com/' + name,
             'isPrivate': private, 'stargazerCount': stars, 'owner': {'login': owner}}}


class ContributionsTests(unittest.TestCase):
    def test_pagination_filtering_and_sort(self):
        pages = [
            {'user': {'pullRequests': {'nodes': [pr('other/Zed', 5), pr('other/a', 5),
                                               pr(oss.USER + '/owned', 99, owner=oss.USER),
                                               pr('other/private', 99, private=True),
                                               pr('other/open', 99, state='OPEN')],
                                       'pageInfo': {'hasNextPage': True, 'endCursor': 'next'}}}},
            {'user': {'pullRequests': {'nodes': [pr('other/a', 5, number=2, state='CLOSED'), pr('other/low', 1), pr('other/a', 5)],
                                       'pageInfo': {'hasNextPage': False, 'endCursor': None}}}},
        ]
        calls = []
        def fetch(query, variables, token):
            calls.append(variables['after'])
            return pages[len(calls) - 1]
        result = oss.repositories('token', fetch=fetch)
        self.assertEqual(calls, [None, 'next'])
        self.assertEqual([(row['name'], sum(len(row[state]) for state in ('MERGED', 'OPEN', 'DRAFT', 'CLOSED'))) for row in result],
                         [('other/open', 1), ('other/a', 2), ('other/Zed', 1), ('other/low', 1)])

    def test_failed_or_bad_pagination_cannot_return_partial_results(self):
        page = {'user': {'pullRequests': {'nodes': [pr('other/repo', 1)],
                                         'pageInfo': {'hasNextPage': True, 'endCursor': 'same'}}}}
        with self.assertRaisesRegex(ValueError, 'cursor'):
            oss.repositories('token', fetch=lambda *_: page)
        with self.assertRaises(RuntimeError):
            oss.repositories('token', fetch=lambda *_: (_ for _ in ()).throw(RuntimeError('rate limit')))

    def test_render_empty_and_markdown(self):
        self.assertIn('No qualifying pull requests', oss.render([]))
        nodes = [pr('other/a', 5, number=3), pr('other/a', 5, number=1),
                 pr('other/a', 5, number=2, state='OPEN'),
                 pr('other/a', 5, number=4, state='CLOSED'),
                 pr('other/b', 1, state='CLOSED')]
        page = {'user': {'pullRequests': {'nodes': nodes,
                'pageInfo': {'hasNextPage': False, 'endCursor': None}}}}
        output = oss.render(oss.repositories('token', fetch=lambda *_: page))
        self.assertIn('| Merged PRs | Open PRs | Draft PRs | Closed (Unmerged) PRs |', output)
        self.assertIn('| **2**: [#1](https://github.com/other/a/pull/1), [#3](https://github.com/other/a/pull/3) | **1**: [#2](https://github.com/other/a/pull/2) | — | **1**: [#4](https://github.com/other/a/pull/4) |', output)
        self.assertIn('| — | — | — | **1**: [#1](https://github.com/other/b/pull/1) |', output)


    def test_draft_classification_is_mutually_exclusive(self):
        nodes = [
            pr('other/a', 5, state='OPEN', number=1),
            pr('other/a', 5, state='OPEN', number=2, draft=True),
            pr('other/a', 5, state='CLOSED', number=3, draft=True),
            pr('other/a', 5, state='MERGED', number=4),
            pr('other/a', 5, state='OPEN', number=2, draft=True),
        ]
        page = {'user': {'pullRequests': {
            'nodes': nodes,
            'pageInfo': {'hasNextPage': False, 'endCursor': None},
        }}}
        row = oss.repositories('token', fetch=lambda *_: page)[0]
        self.assertEqual(list(row['OPEN']), [1])
        self.assertEqual(list(row['DRAFT']), [2])
        self.assertEqual(list(row['CLOSED']), [3])
        self.assertEqual(list(row['MERGED']), [4])
        self.assertIn('[#2](https://github.com/other/a/pull/2)',
                      oss.render([row]))
        self.assertIn('isDraft', oss.QUERY)

    def test_invalid_draft_status_is_rejected(self):
        node = pr('other/a', 5, state='OPEN', draft='false')
        page = {'user': {'pullRequests': {
            'nodes': [node],
            'pageInfo': {'hasNextPage': False, 'endCursor': None},
        }}}
        with self.assertRaisesRegex(ValueError, 'draft status'):
            oss.repositories('token', fetch=lambda *_: page)


    def test_contribution_summary_and_merge_rate(self):
        rows = [{
            'MERGED': {1: 'url', 2: 'url', 3: 'url'},
            'OPEN': {4: 'url'},
            'DRAFT': {5: 'url'},
            'CLOSED': {6: 'url'},
        }]
        summary = oss.render_summary(rows)
        self.assertIn('6 pull requests across 1 repository', summary)
        self.assertIn('Merged: **3**', summary)
        self.assertIn('Open: **1**', summary)
        self.assertIn('Draft: **1**', summary)
        self.assertIn('Closed (unmerged): **1**', summary)
        self.assertIn('**75.0%**', summary)

    def test_merge_rate_without_resolved_pull_requests(self):
        rows = [{
            'MERGED': {},
            'OPEN': {1: 'url'},
            'DRAFT': {},
            'CLOSED': {},
        }]
        self.assertIn('**N/A**', oss.render_summary(rows))
        self.assertIn('**N/A**', oss.render_summary([]))


    def test_star_formatting_and_cell_counts(self):
        rows = [{
            'name': 'other/a',
            'url': 'https://github.com/other/a',
            'stars': 109217,
            'MERGED': {
                1: 'https://github.com/other/a/pull/1',
                2: 'https://github.com/other/a/pull/2',
            },
            'OPEN': {},
            'DRAFT': {},
            'CLOSED': {},
        }]
        output = oss.render(rows)
        self.assertIn('| 109,217 |', output)
        self.assertIn('**2**: [#1]', output)
        self.assertIn('[#2](https://github.com/other/a/pull/2)', output)
        self.assertIn('| — | — | — |', output)


    def test_total_row_and_status_indicators(self):
        rows = [{
            'name': 'other/a',
            'url': 'https://github.com/other/a',
            'stars': 100,
            'MERGED': {1: 'https://github.com/other/a/pull/1'},
            'OPEN': {2: 'https://github.com/other/a/pull/2'},
            'DRAFT': {3: 'https://github.com/other/a/pull/3'},
            'CLOSED': {},
        }]
        output = oss.render(rows)
        self.assertIn(
            '| **Total** | — | **1** | **1** | **1** | **0** |',
            output,
        )
        for icon in (
            ':purple_circle:', ':green_circle:',
            ':white_circle:', ':red_circle:',
        ):
            self.assertIn(icon, output)

    def test_section_placement_move_idempotence_and_safety(self):
        base = '# Profile\n\n## Selected projects\n\n### Group\n\n- project\n\n## Next\n\ncontent\n'
        updated = oss.update_readme(base, 'table')
        self.assertIn('- project\n\n## OSS Contributions\n\n', updated)
        self.assertEqual(oss.update_readme(updated, 'table'), updated)
        moved = base + '## OSS Contributions\n\n' + oss.START + '\nold\n' + oss.END + '\n\n'
        self.assertEqual(oss.update_readme(moved, 'table'), updated)
        for invalid in [base.replace('## Selected projects', '## Other'),
                        base.replace('## Next', '### Next'),
                        updated + oss.START,
                        updated.replace(oss.END, ''),
                        updated.replace(oss.START, oss.START + '\n' + oss.START)]:
            with self.assertRaises(ValueError):
                oss.update_readme(invalid, 'table')


if __name__ == '__main__':
    unittest.main()
