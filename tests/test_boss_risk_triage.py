import unittest

from tools.triage_boss_matrix import next_risk_case, refresh_suite_proposal, risk_factors, triage


class BossRiskTriageTests(unittest.TestCase):
    def test_retest_does_not_inherit_historical_pass(self):
        suite = {'cases': [
            {'arena': 'a', 'kind': 'control', 'status': 'pass'},
            {'arena': 'a', 'donor': 'b', 'kind': 'encounter', 'status': 'pending',
             'previous_results': [{'status': 'pass'}]},
        ]}
        report = triage(suite, arenas=['a'], donors=['a', 'b', 'c'],
                        routes={('a', 'b')}, checkpoints={'a'})
        rows = {r['donor']: r for r in report['pairs']}
        self.assertEqual({'untested': 2}, report['counts'])
        self.assertTrue(rows['b']['ready'])
        self.assertFalse(rows['c']['ready'])
        self.assertEqual('not-in-suite', rows['c']['smoke_status'])
        self.assertEqual(2, report['candidate_pair_count'])

    def test_failed_first_and_invalid_not_passed(self):
        suite = {'cases': [
            {'arena': 'a', 'kind': 'control', 'status': 'fail'},
            {'arena': 'a', 'donor': 'b', 'kind': 'encounter', 'status': 'fail'},
            {'arena': 'a', 'donor': 'ludwig', 'kind': 'encounter', 'status': 'invalid'},
        ]}
        report = triage(suite, arenas=['a'], donors=['b', 'ludwig'],
                        routes={('a', 'b'), ('a', 'ludwig')}, checkpoints={'a'})
        self.assertEqual('b', report['pairs'][0]['donor'])
        self.assertEqual({'failed': 1, 'untested': 1}, report['counts'])
        self.assertEqual(0, report['ready_count'])

    def test_geometry_and_phase_risks_are_cumulative(self):
        cramped = risk_factors('micolash', 'ludwig')
        open_room = risk_factors('rom', 'ludwig')
        self.assertGreater(sum(f['points'] for f in cramped), sum(f['points'] for f in open_room))
        self.assertTrue(any('transformation' in f['reason'] for f in cramped))

    def test_duplicate_evidence_rejected(self):
        case = {'arena': 'a', 'donor': 'b', 'kind': 'encounter', 'status': 'pass'}
        with self.assertRaises(ValueError):
            triage({'cases': [case, case]}, arenas=['a'], donors=['b'], routes=set())

    def test_newly_registered_case_needs_suite_refresh(self):
        suite = {'cases': [
            {'arena': 'a', 'kind': 'control', 'status': 'pass'},
            {'arena': 'a', 'donor': 'b', 'kind': 'encounter', 'status': 'adapter-missing'},
        ]}
        row = triage(suite, arenas=['a'], donors=['b'], routes={('a', 'b')},
                     checkpoints={'a'})['pairs'][0]
        self.assertEqual('untested', row['outcome'])
        self.assertFalse(row['ready'])
        self.assertIn('smoke case requires queue refresh', row['blockers'])

    def test_pending_queue_ranks_risk_but_controls_unlock_first(self):
        suite = {'cases': [
            {'id': 'micolash--vanilla', 'arena': 'micolash', 'donor': None,
             'kind': 'control', 'status': 'pass'},
            {'id': 'micolash--beast-possessed-soul', 'arena': 'micolash',
             'donor': 'beast-possessed-soul', 'kind': 'encounter', 'status': 'pending'},
            {'id': 'micolash--ludwig', 'arena': 'micolash', 'donor': 'ludwig',
             'kind': 'encounter', 'status': 'pending'},
            {'id': 'rom--vanilla', 'arena': 'rom', 'donor': None,
             'kind': 'control', 'status': 'pending'},
        ]}
        self.assertEqual('rom--vanilla', next_risk_case(suite, {'micolash', 'rom'}))
        self.assertEqual('micolash--ludwig', next_risk_case(suite, {'micolash'}))
        self.assertIsNone(next_risk_case(suite, {'micolash'},
                         session={'current_case': 'micolash--beast-possessed-soul'}))
        self.assertEqual('micolash--ludwig', next_risk_case(suite, {'micolash'},
                         session={'current_case': 'micolash--vanilla'}))

    def test_refresh_preserves_observations_and_active_case(self):
        suite = {'cases': [
            {'id': 'a--b', 'kind': 'encounter', 'status': 'adapter-missing',
             'previous_results': [{'status': 'fail'}]},
            {'id': 'a--c', 'kind': 'encounter', 'status': 'pass', 'notes': 'fought'},
            {'id': 'a--d', 'kind': 'encounter', 'status': 'adapter-missing'},
        ]}
        proposal, changed = refresh_suite_proposal(suite, {'a--b', 'a--c', 'a--d'}, current_case='a--d')
        self.assertEqual(['a--b'], changed)
        self.assertEqual('adapter-missing', suite['cases'][0]['status'])
        self.assertEqual(suite['cases'][0]['previous_results'], proposal['cases'][0]['previous_results'])
        self.assertEqual(suite['cases'][1:], proposal['cases'][1:])


if __name__ == '__main__':
    unittest.main()
