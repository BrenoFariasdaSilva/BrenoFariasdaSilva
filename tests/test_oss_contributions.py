import importlib.util
from pathlib import Path
import unittest


spec = importlib.util.spec_from_file_location('oss', Path(__file__).parents[1] / 'scripts' / 'oss_contributions.py')
oss = importlib.util.module_from_spec(spec)
spec.loader.exec_module(oss)


def pr(name, stars, owner='other', author=oss.USER, private=False, merged='2026-01-01'):
    return {'mergedAt': merged, 'author': {'login': author}, 'repository':
            {'nameWithOwner': name, 'url': 'https://github.com/' + name,
             'isPrivate': private, 'stargazerCount': stars, 'owner': {'login': owner}}}


class ContributionsTests(unittest.TestCase):
    def test_pagination_filtering_and_sort(self):
        pages = [
            {'user': {'pullRequests': {'nodes': [pr('other/Zed', 5), pr('other/a', 5),
                                               pr(oss.USER + '/owned', 99, owner=oss.USER),
                                               pr('other/private', 99, private=True),
                                               pr('other/open', 99, merged=None)],
                                       'pageInfo': {'hasNextPage': True, 'endCursor': 'next'}}}},
            {'user': {'pullRequests': {'nodes': [pr('other/a', 5), pr('other/low', 1)],
                                       'pageInfo': {'hasNextPage': False, 'endCursor': None}}}},
        ]
        calls = []
        def fetch(query, variables, token):
            calls.append(variables['after'])
            return pages[len(calls) - 1]
        result = oss.repositories('token', fetch=fetch)
        self.assertEqual(calls, [None, 'next'])
        self.assertEqual([(row['name'], row['count']) for row in result],
                         [('other/a', 2), ('other/Zed', 1), ('other/low', 1)])

    def test_failed_or_bad_pagination_cannot_return_partial_results(self):
        page = {'user': {'pullRequests': {'nodes': [pr('other/repo', 1)],
                                         'pageInfo': {'hasNextPage': True, 'endCursor': 'same'}}}}
        with self.assertRaisesRegex(ValueError, 'cursor'):
            oss.repositories('token', fetch=lambda *_: page)
        with self.assertRaises(RuntimeError):
            oss.repositories('token', fetch=lambda *_: (_ for _ in ()).throw(RuntimeError('rate limit')))

    def test_render_empty_and_markdown(self):
        self.assertIn('No qualifying merged', oss.render([]))
        self.assertIn(r'other/a\|b', oss.render([{'name': 'other/a|b', 'url': 'https://github.com/other/a',
                                                 'stars': 1, 'count': 2}]))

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
