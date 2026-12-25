import importlib.util
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from rdflib import Graph

REPO_ROOT = Path(__file__).resolve().parent.parent
_VALIDATOR_PATH = REPO_ROOT / "tools" / "docker-pyshacl" / "validate_dcat_ap_es.py"
_SPEC = importlib.util.spec_from_file_location("validate_dcat_ap_es", _VALIDATOR_PATH)
validate_dcat_ap_es = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(validate_dcat_ap_es)
Validator = validate_dcat_ap_es.Validator


SAMPLE_SHAPE_TTL = """
@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix dcat: <http://www.w3.org/ns/dcat#> .
@prefix dct: <http://purl.org/dc/terms/> .
@prefix ex: <http://example.org/> .

ex:DatasetShape
    a sh:NodeShape ;
    sh:targetClass dcat:Dataset ;
    sh:property [
        sh:path dct:title ;
        sh:minCount 1 ;
        sh:severity sh:Violation ;
    ] ;
    sh:property [
        sh:path dct:description ;
        sh:minCount 1 ;
        sh:severity sh:Warning ;
    ] .
"""

CONFORMANT_DATA_TTL = """
@prefix dcat: <http://www.w3.org/ns/dcat#> .
@prefix dct: <http://purl.org/dc/terms/> .

<http://example.org/dataset/1>
    a dcat:Dataset ;
    dct:title "Dataset de prueba"@es ;
    dct:description "Descripción de prueba"@es .
"""

WARNING_ONLY_DATA_TTL = """
@prefix dcat: <http://www.w3.org/ns/dcat#> .
@prefix dct: <http://purl.org/dc/terms/> .

<http://example.org/dataset/1>
    a dcat:Dataset ;
    dct:title "Dataset de prueba"@es .
"""

VIOLATION_DATA_TTL = """
@prefix dcat: <http://www.w3.org/ns/dcat#> .
@prefix dct: <http://purl.org/dc/terms/> .

<http://example.org/dataset/1>
    a dcat:Dataset ;
    dct:description "Sin título"@es .
"""


class TestValidateDcatApEs(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.repo_root = Path(self._tmpdir.name)
        (self.repo_root / "tests").mkdir(parents=True)
        (self.repo_root / "shacl" / "1.0.0").mkdir(parents=True)
        (self.repo_root / "examples" / "ttl" / "1.0.0").mkdir(parents=True)

        (self.repo_root / "shacl" / "1.0.0" / "sample_shape.ttl").write_text(
            SAMPLE_SHAPE_TTL, encoding="utf-8"
        )
        (self.repo_root / "examples" / "ttl" / "1.0.0" / "conformant.ttl").write_text(
            CONFORMANT_DATA_TTL, encoding="utf-8"
        )
        (self.repo_root / "examples" / "ttl" / "1.0.0" / "warnings.ttl").write_text(
            WARNING_ONLY_DATA_TTL, encoding="utf-8"
        )
        (self.repo_root / "examples" / "ttl" / "1.0.0" / "violation.ttl").write_text(
            VIOLATION_DATA_TTL, encoding="utf-8"
        )

    def tearDown(self):
        self._tmpdir.cleanup()

    def _write_test_ini(self, content: str):
        (self.repo_root / "tests" / "test.ini").write_text(content, encoding="utf-8")

    def _read_summary(self) -> str:
        summary_path = self.repo_root / "tests" / "validation-reports" / "SUMMARY.md"
        return summary_path.read_text(encoding="utf-8")

    def test_warnings_case_fails_when_pyshacl_raises_exception(self):
        self._write_test_ini(
            """
[minimal_case]
name = Minimal Case
file = 1.0.0/warnings.ttl
shapes = sample_shape.ttl
expect = warnings
"""
        )
        validator = Validator(str(self.repo_root), mode="shacl-only")

        with (
            mock.patch.object(validator, "run_command", return_value=(0, "", "")),
            mock.patch.object(
                validate_dcat_ap_es,
                "validate",
                side_effect=RuntimeError("ConstraintLoadError: invalid shape"),
            ),
        ):
            passed = validator.phase_2_semantic()

        validator.generate_summary()
        summary = self._read_summary()

        self.assertFalse(passed)
        self.assertEqual(validator.shacl_errors, 1)
        self.assertIn("| Minimal Case | Avisos permitidos | ❌ ERROR |", summary)

    def test_warnings_summary_marks_error_on_syntax_failure_and_missing_report(self):
        self._write_test_ini(
            """
[minimal_syntax_err]
name = Minimal Syntax Error
file = 1.0.0/warnings.ttl
shapes = sample_shape.ttl
expect = warnings
"""
        )
        validator = Validator(str(self.repo_root), mode="shacl-only")

        with mock.patch.object(
            validator,
            "run_command",
            return_value=(1, "", "rapper: Error - syntax error"),
        ):
            passed = validator.phase_2_semantic()

        validator.generate_summary()
        summary = self._read_summary()

        self.assertFalse(passed)
        self.assertEqual(validator.shacl_errors, 1)
        self.assertIn("| Minimal Syntax Error | Avisos permitidos | ❌ ERROR |", summary)

        # Also verify missing report file is never reported as passing
        report_file = (
            self.repo_root
            / "tests"
            / "validation-reports"
            / "minimal_syntax_err-report.ttl"
        )
        os.remove(report_file)
        validator.generate_summary()
        summary_missing = self._read_summary()
        self.assertIn(
            "| Minimal Syntax Error | Avisos permitidos | ❌ ERROR |", summary_missing
        )

    def test_phase_2_fails_when_configured_shape_file_is_missing(self):
        self._write_test_ini(
            """
[missing_shape_case]
name = Missing Shape Case
file = 1.0.0/violation.ttl
shapes = does_not_exist.ttl
expect = conformant
"""
        )
        validator = Validator(str(self.repo_root), mode="shacl-only")

        with mock.patch.object(validator, "run_command", return_value=(0, "", "")):
            passed = validator.phase_2_semantic()

        validator.generate_summary()
        summary = self._read_summary()

        self.assertFalse(passed)
        self.assertEqual(validator.shacl_errors, 1)
        self.assertIn(
            "| Missing Shape Case | Conformidad completa | ❌ ERROR |", summary
        )

    def test_phase_2_fails_cleanly_when_shape_file_has_invalid_turtle(self):
        (self.repo_root / "shacl" / "1.0.0" / "broken_shape.ttl").write_text(
            "@prefix bad syntax {{{", encoding="utf-8"
        )
        self._write_test_ini(
            """
[broken_shape_case]
name = Broken Shape Case
file = 1.0.0/warnings.ttl
shapes = broken_shape.ttl
expect = warnings
"""
        )
        validator = Validator(str(self.repo_root), mode="shacl-only")

        with mock.patch.object(validator, "run_command", return_value=(0, "", "")):
            passed = validator.phase_2_semantic()

        validator.generate_summary()
        summary = self._read_summary()

        self.assertFalse(passed)
        self.assertEqual(validator.shacl_errors, 1)
        self.assertIn("| Broken Shape Case | Avisos permitidos | ❌ ERROR |", summary)

    def test_phase_2_and_summary_fail_on_unknown_expect_value(self):
        self._write_test_ini(
            """
[unknown_expect_case]
name = Unknown Expect Case
file = 1.0.0/conformant.ttl
shapes = sample_shape.ttl
expect = invalid_mode
"""
        )
        validator = Validator(str(self.repo_root), mode="shacl-only")

        with mock.patch.object(validator, "run_command", return_value=(0, "", "")):
            passed = validator.phase_2_semantic()

        validator.generate_summary()
        summary = self._read_summary()

        self.assertFalse(passed)
        self.assertEqual(validator.shacl_errors, 1)
        self.assertIn("❌ ERROR |", summary)
        self.assertNotIn("✅ CORRECTO", summary)

    def test_warnings_case_fails_when_conforms_false_without_violation_text(self):
        self._write_test_ini(
            """
[non_conformant_no_text]
name = Non Conformant Case
file = 1.0.0/warnings.ttl
shapes = sample_shape.ttl
expect = warnings
"""
        )
        validator = Validator(str(self.repo_root), mode="shacl-only")
        report_graph = Graph().parse(
            data="""
@prefix sh: <http://www.w3.org/ns/shacl#> .
[] a sh:ValidationReport ;
   sh:conforms false .
""",
            format="turtle",
        )

        with (
            mock.patch.object(validator, "run_command", return_value=(0, "", "")),
            mock.patch.object(
                validate_dcat_ap_es,
                "validate",
                return_value=(False, report_graph, "Conforms: False\nFailure without keyword"),
            ),
        ):
            passed = validator.phase_2_semantic()

        validator.generate_summary()
        summary = self._read_summary()

        self.assertFalse(passed)
        self.assertEqual(validator.shacl_errors, 1)
        self.assertIn(
            "| Non Conformant Case | Avisos permitidos | ❌ ERROR |", summary
        )

    def test_summary_parses_rdf_report_regardless_of_turtle_formatting(self):
        self._write_test_ini(
            """
[custom_prefix_ok]
name = Custom Prefix OK
file = 1.0.0/conformant.ttl
shapes = sample_shape.ttl
expect = conformant

[bnode_result_warn]
name = BNode Result Warn
file = 1.0.0/warnings.ttl
shapes = sample_shape.ttl
expect = conformant
"""
        )
        validator = Validator(str(self.repo_root), mode="shacl-only")
        validator.phase_2_executed = True

        # Custom prefix and typed boolean literal instead of `sh:conforms true`
        (
            self.repo_root
            / "tests"
            / "validation-reports"
            / "custom_prefix_ok-report.ttl"
        ).write_text(
            """
@prefix s: <http://www.w3.org/ns/shacl#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .

_:rep a s:ValidationReport ;
    s:conforms "true"^^xsd:boolean .
""",
            encoding="utf-8",
        )

        # Explicit blank node ID instead of inline `sh:result [` syntax
        (
            self.repo_root
            / "tests"
            / "validation-reports"
            / "bnode_result_warn-report.ttl"
        ).write_text(
            """
@prefix sh: <http://www.w3.org/ns/shacl#> .

_:rep a sh:ValidationReport ;
    sh:conforms true ;
    sh:result _:res1 .

_:res1 a sh:ValidationResult ;
    sh:resultSeverity sh:Warning .
""",
            encoding="utf-8",
        )

        validator.generate_summary()
        summary = self._read_summary()

        self.assertIn(
            "| Custom Prefix OK | Conformidad completa | ✅ CORRECTO |", summary
        )
        self.assertIn(
            "| BNode Result Warn | Conformidad completa | ❌ ERROR |", summary
        )

    def test_missing_data_file_clears_stale_report_for_summary(self):
        self._write_test_ini(
            """
[missing_data_case]
name = Missing Data Case
file = 1.0.0/nonexistent.ttl
shapes = sample_shape.ttl
expect = conformant
"""
        )
        validator = Validator(str(self.repo_root), mode="shacl-only")

        # Simulate a stale passing report left over from an earlier run
        stale_report = (
            self.repo_root
            / "tests"
            / "validation-reports"
            / "missing_data_case-report.ttl"
        )
        stale_report.write_text(
            """
@prefix sh: <http://www.w3.org/ns/shacl#> .
[] a sh:ValidationReport ;
   sh:conforms true .
""",
            encoding="utf-8",
        )

        passed = validator.phase_2_semantic()
        validator.generate_summary()
        summary = self._read_summary()

        self.assertFalse(passed)
        self.assertEqual(validator.shacl_errors, 1)
        self.assertIn(
            "| Missing Data Case | Conformidad completa | ❌ ERROR |", summary
        )

    def test_valid_conformant_warnings_and_violation_cases_with_real_pyshacl(self):
        self._write_test_ini(
            """
[case_conformant_pass]
name = Conformant Pass
file = 1.0.0/conformant.ttl
shapes = sample_shape.ttl
expect = conformant

[case_warnings_pass]
name = Warnings Pass
file = 1.0.0/warnings.ttl
shapes = sample_shape.ttl
expect = warnings

[case_conformant_fail_on_warning]
name = Conformant Fail On Warning
file = 1.0.0/warnings.ttl
shapes = sample_shape.ttl
expect = conformant

[case_warnings_fail_on_violation]
name = Warnings Fail On Violation
file = 1.0.0/violation.ttl
shapes = sample_shape.ttl
expect = warnings
"""
        )
        validator = Validator(str(self.repo_root), mode="shacl-only")

        with mock.patch.object(validator, "run_command", return_value=(0, "", "")):
            passed = validator.phase_2_semantic()

        validator.generate_summary()
        summary = self._read_summary()

        self.assertFalse(passed)
        self.assertEqual(validator.shacl_errors, 2)
        self.assertIn(
            "| Conformant Pass | Conformidad completa | ✅ CORRECTO |", summary
        )
        self.assertIn("| Warnings Pass | Avisos permitidos | ✅ CORRECTO |", summary)
        self.assertIn(
            "| Conformant Fail On Warning | Conformidad completa | ❌ ERROR |", summary
        )
        self.assertIn(
            "| Warnings Fail On Violation | Avisos permitidos | ❌ ERROR |", summary
        )


if __name__ == "__main__":
    unittest.main()
