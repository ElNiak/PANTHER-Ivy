import glob
from typing import Dict, List


class IvyOutputPatternMixin:
    """
    Mixin that names the Ivy tester's own result files for the record of a run.

    PANTHER's general list (IServiceManager.get_output_patterns) names the files
    that every service has, such as stdout.log, and those are what the analysis
    grades. This mixin adds the files that only an Ivy tester has, through the
    hook for additional files, so the general list stays in force. The class
    that uses the mixin must list it before IServiceManager's subclasses, whose
    own hook names no file.
    """

    def get_additional_output_discovery_patterns(self) -> Dict[str, List[str]]:
        """
        Get the tester's own result files, in its log folder.

        They join the record of a run and never count for its verdict. An output
        is collected under "<type>_<service>", and the analysis takes a key with
        stdout, stderr or compile_status in such a place for text to grade
        (IvyAnalysisMixin._parse_output_key). The types here therefore say
        output, errors and result instead.

        Returns:
            Dict[str, List[str]]: For each output type the one file it names.
        """
        return {
            "pre_compile_output": ["pre-compile/stdout.log"],
            "pre_compile_errors": ["pre-compile/stderr.log"],
            "pre_compile_setup_log": ["pre-compile/ivy_setup.log"],
            "compile_output": ["compile/stdout.log"],
            "compile_errors": ["compile/stderr.log"],
            "compile_setup_log": ["compile/ivy_setup.log"],
            "compile_log": ["compile/ivy_compile.log"],
            "compile_result": ["compile/compilation_status.txt"],
            "post_compile_output": ["post-compile/stdout.log"],
            "post_compile_errors": ["post-compile/stderr.log"],
            "post_compile_log": ["ivy_post_compile.log"],
            # The general list names these two for some protocols only, and the
            # second one in the log folder itself
            "pcap": [f"{glob.escape(self.service_name)}.pcap"],
            "sslkeylog": ["artifacts/sslkeylogfile.txt"],
        }
