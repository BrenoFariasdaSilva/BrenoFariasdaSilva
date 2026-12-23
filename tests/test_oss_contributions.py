from datetime import date
import importlib.util
from pathlib import Path
import unittest
from xml.etree import ElementTree as ET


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
        self.assertIn('6 pull requests', summary)
        self.assertIn('1 repository', summary)
        self.assertIn('merged: 3', summary)
        self.assertIn('open: 1', summary)
        self.assertIn('draft: 1', summary)
        self.assertIn('closed unmerged: 1', summary)
        self.assertIn('75.0%', summary)
        self.assertIn('src="assets/oss-contributions.svg"', summary)
        self.assertTrue(summary.startswith('<p align="center">'))
        self.assertTrue(summary.endswith('</p>'))

    def test_merge_rate_without_resolved_pull_requests(self):
        rows = [{
            'MERGED': {},
            'OPEN': {1: 'url'},
            'DRAFT': {},
            'CLOSED': {},
        }]
        self.assertIn('N/A', oss.render_summary(rows))
        self.assertIn('N/A', oss.render_summary([]))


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
        svg = oss.render_summary_svg(rows)
        for color in (
            '#8957E5', '#3FB950', '#8B949E', '#F85149',
        ):
            self.assertIn(color, svg)


    def test_markdown_has_real_newlines_and_valid_table_structure(self):
        rows = [{
            'name': 'other/a',
            'url': 'https://github.com/other/a',
            'stars': 109321,
            'MERGED': {1: 'https://github.com/other/a/pull/1'},
            'OPEN': {2: 'https://github.com/other/a/pull/2'},
            'DRAFT': {3: 'https://github.com/other/a/pull/3'},
            'CLOSED': {4: 'https://github.com/other/a/pull/4'},
        }]

        output = oss.render(rows, updated_on=date(2026, 12, 23))

        # Reject literal backslash-n sequences.
        self.assertNotIn(chr(92) + 'n', output)

        lines = output.splitlines()

        self.assertTrue(lines[0].startswith('<p align="center">'))
        self.assertTrue(
            lines[0].endswith(' /></p>')
        )
        self.assertIn('4 pull requests', lines[0])
        self.assertIn('50.0%', lines[0])
        self.assertEqual(lines[1], '')

        header = (
            '| Repository | Stars | Merged PRs | Open PRs | '
            'Draft PRs | Closed (Unmerged) PRs |'
        )

        self.assertEqual(lines[2], header)
        self.assertEqual(
            lines[3],
            '| --- | ---: | --- | --- | --- | --- |',
        )

        table = [line for line in lines if line.startswith('|')]
        self.assertEqual(len(table), 4)

        for line in table:
            self.assertTrue(line.endswith('|'))
            self.assertEqual(line.count('|'), 7)

        self.assertIn('| 109,321 |', table[2])

        for number in range(1, 5):
            self.assertIn(
                f"[#{number}](https://github.com/other/a/pull/{number})",
                table[2],
            )

        self.assertEqual(
            table[-1],
            f'| **Total** | {chr(8212)} | **1** | **1** | **1** | **1** |',
        )

        self.assertEqual(lines[-2], '')
        self.assertEqual(
            lines[-1],
            '*Last updated: 2026-12-23 (UTC)*',
        )

    def test_refresh_date_and_idempotence(self):
        day = date(2026, 12, 23)

        first = oss.render([], updated_on=day)
        second = oss.render([], updated_on=day)

        self.assertEqual(first, second)
        self.assertNotIn(chr(92) + 'n', first)
        self.assertTrue(
            first.endswith('*Last updated: 2026-12-23 (UTC)*')
        )
        self.assertNotEqual(
            first,
            oss.render([], updated_on=date(2026, 12, 24)),
        )

    def test_broken_readme_section_is_replaced(self):
        base = chr(10).join([
            '# Profile',
            '',
            '## Selected projects',
            '',
            '- Project',
            '',
            '## Next',
            '',
            'Unrelated content',
            '',
        ])

        broken = oss.update_readme(
            base,
            'Broken' + chr(92) + 'n' + 'table',
        )

        fixed_content = oss.render(
            [],
            updated_on=date(2026, 12, 23),
        )

        fixed = oss.update_readme(broken, fixed_content)

        self.assertNotIn(chr(92) + 'n', fixed)
        self.assertIn('Unrelated content', fixed)
        self.assertEqual(fixed.count(oss.START), 1)
        self.assertEqual(fixed.count(oss.END), 1)
        self.assertEqual(
            oss.update_readme(fixed, fixed_content),
            fixed,
        )


    def test_svg_reference_design_and_statistics(self):
        counts = {
            'MERGED': 25,
            'OPEN': 19,
            'DRAFT': 2,
            'CLOSED': 7,
        }

        rows = [{
            state: {i: 'url' for i in range(count)}
            for state, count in counts.items()
        }]

        svg = oss.render_summary_svg(rows)
        root = ET.fromstring(svg)

        ns = {'s': 'http://www.w3.org/2000/svg'}

        self.assertEqual(
            root.tag,
            '{http://www.w3.org/2000/svg}svg',
        )

        self.assertEqual(root.attrib['viewBox'], '0 0 768 260')
        self.assertEqual(root.attrib['role'], 'img')

        def element(identifier):
            result = root.find(
                f".//*[@id='{identifier}']",
                ns,
            )
            self.assertIsNotNone(result)
            return result

        self.assertEqual(element('total-prs').text, '53')
        self.assertEqual(element('repositories').text, '1')
        self.assertEqual(element('merge-rate').text, '78.1%')

        expected_percentages = {
            'MERGED': '47.2%',
            'OPEN': '35.8%',
            'DRAFT': '3.8%',
            'CLOSED': '13.2%',
        }

        expected_colors = {
            'MERGED': '#8957E5',
            'OPEN': '#3FB950',
            'DRAFT': '#8B949E',
            'CLOSED': '#F85149',
        }

        total_width = 0.0
        expected_x = oss.BAR_X

        for state in oss.STATES:
            key = state.lower()

            self.assertEqual(
                element(f'count-{key}').text,
                str(counts[state]),
            )

            self.assertEqual(
                element(f'percentage-{key}').text,
                expected_percentages[state],
            )

            bar = element(f'bar-{key}')

            self.assertEqual(
                bar.attrib['fill'],
                expected_colors[state],
            )

            width = float(bar.attrib['width'])

            self.assertAlmostEqual(
                width,
                oss.BAR_WIDTH * counts[state] / 53,
                places=5,
            )

            self.assertAlmostEqual(
                float(bar.attrib['x']),
                expected_x,
                places=5,
            )

            total_width += width
            expected_x += width

        self.assertAlmostEqual(
            total_width,
            oss.BAR_WIDTH,
            places=5,
        )

        self.assertIn('#1B1B1B', svg)
        self.assertIn('#3D3D3D', svg)
        self.assertIn('rx="15"', svg)

        self.assertEqual(svg, oss.render_summary_svg(rows))
        self.assertNotIn(chr(92) + 'n', svg)

    def test_svg_empty_dataset(self):
        svg = oss.render_summary_svg([])
        root = ET.fromstring(svg)

        def element(identifier):
            return root.find(f".//*[@id='{identifier}']")

        self.assertEqual(element('total-prs').text, '0')
        self.assertEqual(element('repositories').text, '0')
        self.assertEqual(element('merge-rate').text, 'N/A')

        for state in oss.STATES:
            key = state.lower()

            self.assertEqual(
                element(f'count-{key}').text,
                '0',
            )
            self.assertEqual(
                element(f'percentage-{key}').text,
                '0.0%',
            )
            self.assertIsNone(element(f'bar-{key}'))

    def test_svg_single_status_occupies_entire_bar(self):
        rows = [{
            'MERGED': {},
            'OPEN': {1: 'url'},
            'DRAFT': {},
            'CLOSED': {},
        }]

        root = ET.fromstring(oss.render_summary_svg(rows))
        bar = root.find(".//*[@id='bar-open']")

        self.assertIsNotNone(bar)

        self.assertEqual(
            float(bar.attrib['width']),
            oss.BAR_WIDTH,
        )

        self.assertEqual(
            root.find(".//*[@id='percentage-open']").text,
            '100.0%',
        )

        self.assertEqual(
            root.find(".//*[@id='merge-rate']").text,
            'N/A',
        )

    def test_card_embedding_and_table_preservation(self):
        rows = [{
            'name': 'other/repo',
            'url': 'https://github.com/other/repo',
            'stars': 12345,
            'MERGED': {
                1: 'https://github.com/other/repo/pull/1',
            },
            'OPEN': {},
            'DRAFT': {},
            'CLOSED': {},
        }]

        output = oss.render(
            rows,
            updated_on=date(2026, 12, 23),
        )

        self.assertEqual(
            output.count('src="assets/oss-contributions.svg"'),
            1,
        )

        self.assertIn(
            '[#1](https://github.com/other/repo/pull/1)',
            output,
        )

        self.assertIn('| 12,345 |', output)

        self.assertTrue(
            output.endswith('*Last updated: 2026-12-23 (UTC)*')
        )

        self.assertNotIn(':purple_circle:', output)
        self.assertNotIn(chr(92) + 'n', output)


    def test_statistics_card_is_centered_and_accessible(self):
        from xml.etree import ElementTree

        summary = oss.render_summary([])
        paragraph = ElementTree.fromstring(summary)

        self.assertEqual(paragraph.tag, 'p')
        self.assertEqual(paragraph.attrib.get('align'), 'center')

        images = paragraph.findall('img')
        self.assertEqual(len(images), 1)

        image = images[0]

        self.assertEqual(
            image.attrib.get('src'),
            'assets/oss-contributions.svg',
        )

        alt = image.attrib.get('alt', '')
        self.assertIn('0 pull requests', alt)
        self.assertIn('0 repositories', alt)
        self.assertIn('N/A', alt)

        self.assertEqual(summary, oss.render_summary([]))
        self.assertNotIn(chr(92) + 'n', summary)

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
