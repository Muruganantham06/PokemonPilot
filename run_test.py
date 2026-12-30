import unittest
import sys
sys.path.insert(0, '.')
from tests.test_mandatory_31_formats import TestMandatory31Formats

suite = unittest.TestLoader().loadTestsFromTestCase(TestMandatory31Formats)
runner = unittest.TextTestRunner(verbosity=2)
result = runner.run(suite)
sys.exit(0 if result.wasSuccessful() else 1)