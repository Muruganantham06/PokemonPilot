import unittest
import sys
sys.path.insert(0, '.')
from tests.test_multiformat_phase3 import TestMultiFormatPhase3

suite = unittest.TestLoader().loadTestsFromTestCase(TestMultiFormatPhase3)
runner = unittest.TextTestRunner(verbosity=2)
result = runner.run(suite)
sys.exit(0 if result.wasSuccessful() else 1)