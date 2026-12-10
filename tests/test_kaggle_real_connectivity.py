"""
Real connectivity tests for Kaggle Cloud Compute.

These tests require:
1. Kaggle CLI installed: pip install kaggle
2. Credentials configured: KAGGLE_USERNAME and KAGGLE_KEY environment variables
3. Network access to kaggle.com

Run with: python -m pytest tests/test_kaggle_real_connectivity.py -v -k "real"
"""

from __future__ import annotations
import os
import unittest
from pathlib import Path
from datetime import datetime

from jarvis.config import KaggleProviderConfig, KaggleConfig
from jarvis.tools.kaggle.connector import KaggleConnector
from jarvis.tools.kaggle.notebook_manager import KaggleNotebookManager, NotebookSpec
from jarvis.tools.kaggle.resource_manager import KaggleResourceManager
from jarvis.tools.kaggle.execution_engine import KaggleExecutionEngine, ExecutionRequest
from jarvis.tools.kaggle.security import KaggleSecurityManager, DataCategory
from jarvis.tools.kaggle.models import InstanceType, NotebookStatus
from jarvis.tools.kaggle.cli_wrapper import KaggleCLIWrapper


# Skip these tests if credentials not available
requires_kaggle_credentials = unittest.skipIf(
    not (os.environ.get("KAGGLE_USERNAME") and os.environ.get("KAGGLE_KEY")),
    "Kaggle credentials not configured (KAGGLE_USERNAME, KAGGLE_KEY)",
)


@requires_kaggle_credentials
class TestKaggleRealConnectivity(unittest.IsolatedAsyncioTestCase):
    """Real connectivity tests requiring Kaggle credentials."""

    def setUp(self):
        self.config = KaggleProviderConfig(
            name="kaggle",
            kind="kaggle",
            enabled=True,
            model="kaggle-cpu",
            base_url="https://www.kaggle.com/api/v1",
            api_key_env="KAGGLE_KEY",
            username_env="KAGGLE_USERNAME",
            timeout_seconds=300.0,
        )
        self.kaggle_config = KaggleConfig(
            enabled=True,
            default_instance_type="cpu",
            allowed_data_categories=("public", "anonymized"),
            require_authorization=True,
        )
        self.connector = KaggleConnector(self.config)

    async def test_01_authentication(self):
        """Test 1: Verify authentication with Kaggle API."""
        await self.connector.authenticate()
        self.assertTrue(self.connector._authenticated)
        self.assertIn("Basic", self.connector._auth_header)
        print(f"✓ Authenticated as {self.connector.config.username()}")

    async def test_02_list_kernels(self):
        """Test 2: List user's kernels."""
        kernels = await self.connector.list_kernels(page=1, page_size=5)
        self.assertIsInstance(kernels, list)
        print(f"✓ Listed {len(kernels)} kernels")
        for k in kernels[:3]:
            print(f"  - {k.title} ({k.id}) - {k.status.value}")

    async def test_03_get_quota(self):
        """Test 3: Get resource quota."""
        quota = await self.connector.get_quota()
        self.assertIsInstance(quota.cpu_hours_remaining, float)
        self.assertIsInstance(quota.gpu_hours_remaining, float)
        self.assertIsInstance(quota.tpu_hours_remaining, float)
        print(
            f"✓ Quota: CPU={quota.cpu_hours_remaining:.1f}h, GPU={quota.gpu_hours_remaining:.1f}h, TPU={quota.tpu_hours_remaining:.1f}h"
        )

    async def test_04_create_and_push_kernel(self):
        """Test 4: Create a kernel and push code using CLI."""
        # Create kernel via API
        kernel = await self.connector.create_kernel(
            title="jarvis-test-kernel", instance_type="cpu", accelerator="none"
        )
        self.assertIsNotNone(kernel.id)
        print(f"✓ Created kernel: {kernel.id}")

        # Push code using CLI wrapper
        cli = KaggleCLIWrapper(timeout_seconds=60)
        with tempfile.TemporaryDirectory() as tmpdir:
            kernel_dir = Path(tmpdir)
            spec = NotebookSpec(
                title="jarvis-test-kernel",
                code="print('Hello from JARVIS!')\nimport sys\nprint(f'Python {sys.version}')",
                instance_type=InstanceType.CPU,
                requirements=[],
            )
            await cli.create_kernel_files(kernel_dir, spec)
            result = await cli.kernels_push(kernel_dir)
            self.assertTrue(result.success, f"Push failed: {result.stderr}")
            print("✓ Pushed kernel code successfully")

    async def test_05_execute_kernel(self):
        """Test 5: Execute kernel and monitor status."""
        # Create and push kernel
        kernel = await self.connector.create_kernel(
            title="jarvis-exec-test", instance_type="cpu", accelerator="none"
        )

        cli = KaggleCLIWrapper(timeout_seconds=60)
        with tempfile.TemporaryDirectory() as tmpdir:
            kernel_dir = Path(tmpdir)
            spec = NotebookSpec(
                title="jarvis-exec-test",
                code="print('Execution test')\nresult = 2 + 2\nprint(f'Result: {result}')",
                instance_type=InstanceType.CPU,
                requirements=[],
            )
            await cli.create_kernel_files(kernel_dir, spec)
            await cli.kernels_push(kernel_dir)

        # Start execution
        session = await self.connector.start_execution(kernel.id)
        self.assertEqual(session.status, NotebookStatus.PENDING)
        print(f"✓ Started execution: {session.session_id}")

        # Monitor until complete (with timeout)
        max_wait = 120  # 2 minutes max
        start_time = datetime.now()
        while session.status in (NotebookStatus.PENDING, NotebookStatus.RUNNING):
            if (datetime.now() - start_time).seconds > max_wait:
                await self.connector.cancel_execution(kernel.id)
                self.fail(f"Execution timed out after {max_wait}s")
            await asyncio.sleep(5)
            session = await self.connector.get_execution_status(kernel.id)

        self.assertEqual(session.status, NotebookStatus.COMPLETE)
        print(f"✓ Execution completed in {session.execution_time_seconds}s")

        # Get output
        output = await self.connector.get_output(kernel.id)
        self.assertIn("Result: 4", output.get("stdout", ""))
        print(f"✓ Output retrieved: {output.get('stdout', '')[:100]}")

    async def test_06_download_files(self):
        """Test 6: Download generated files."""
        kernel = await self.connector.create_kernel(
            title="jarvis-files-test", instance_type="cpu", accelerator="none"
        )

        cli = KaggleCLIWrapper(timeout_seconds=60)
        with tempfile.TemporaryDirectory() as tmpdir:
            kernel_dir = Path(tmpdir)
            spec = NotebookSpec(
                title="jarvis-files-test",
                code="import json\ndata = {'test': 'value', 'number': 42}\nwith open('output.json', 'w') as f:\n    json.dump(data, f)\nprint('File created')",
                instance_type=InstanceType.CPU,
                requirements=[],
            )
            await cli.create_kernel_files(kernel_dir, spec)
            await cli.kernels_push(kernel_dir)

        session = await self.connector.start_execution(kernel.id)
        max_wait = 120
        start_time = datetime.now()
        while session.status in (NotebookStatus.PENDING, NotebookStatus.RUNNING):
            if (datetime.now() - start_time).seconds > max_wait:
                await self.connector.cancel_execution(kernel.id)
                self.fail(f"Execution timed out after {max_wait}s")
            await asyncio.sleep(5)
            session = await self.connector.get_execution_status(kernel.id)

        # Download files
        with tempfile.TemporaryDirectory() as tmpdir:
            destination = Path(tmpdir) / "downloads"
            manager = KaggleNotebookManager(self.connector, cli_wrapper=cli)
            files = await manager.download_files(kernel.id, destination)
            print(f"✓ Downloaded {len(files)} files")
            for f in files:
                print(f"  - {f}")
                if f.name == "output.json":
                    content = f.read_text()
                    self.assertIn("test", content)
                    self.assertIn("42", content)

    async def test_07_resource_manager(self):
        """Test 7: Resource manager discovers resources."""
        resource_manager = KaggleResourceManager(self.connector, self.kaggle_config)
        resources = await resource_manager.discover_resources()
        self.assertIsNotNone(resources.recommended_instance)
        self.assertIsInstance(resources.available_accelerators, list)
        self.assertIsInstance(resources.estimated_wait_time_minutes, int)
        print(f"✓ Recommended instance: {resources.recommended_instance.value}")
        print(f"✓ Available accelerators: {[a.value for a in resources.available_accelerators]}")
        print(f"✓ Estimated wait time: {resources.estimated_wait_time_minutes} min")

        # Check quota
        quota_ok = await resource_manager.check_quota_sufficient(InstanceType.CPU, 1.0)
        self.assertTrue(quota_ok)
        print(f"✓ CPU quota sufficient: {quota_ok}")

    async def test_08_execution_engine(self):
        """Test 8: Full execution engine pipeline."""
        resource_manager = KaggleResourceManager(self.connector, self.kaggle_config)
        security_manager = KaggleSecurityManager(self.kaggle_config)
        cli = KaggleCLIWrapper(timeout_seconds=300)

        notebook_manager = KaggleNotebookManager(
            self.connector, security_manager=security_manager, cli_wrapper=cli
        )

        engine = KaggleExecutionEngine(
            notebook_manager=notebook_manager,
            resource_manager=resource_manager,
            security_manager=security_manager,
            cli_wrapper=cli,
        )

        request = ExecutionRequest(
            code="print('Full pipeline test')\nimport platform\nprint(f'Platform: {platform.platform()}')",
            instance_type=InstanceType.CPU,
            timeout_seconds=120,
            auto_select_accelerator=True,
        )

        result = await engine.execute(request)
        self.assertTrue(result.success)
        self.assertIn("Full pipeline test", result.output)
        self.assertIn("Platform:", result.output)
        print(f"✓ Engine execution successful: {result.execution_time_seconds:.1f}s")
        print(f"✓ Output: {result.output[:200]}")

    async def test_09_security_check(self):
        """Test 9: Security manager blocks restricted data."""
        security = KaggleSecurityManager(
            allowed_categories={DataCategory.PUBLIC, DataCategory.ANONYMIZED}
        )

        # Public data should pass
        result = security.check_data_transfer("print('hello world')")
        self.assertTrue(result.allowed)
        self.assertEqual(result.category, DataCategory.PUBLIC)

        # Credentials should be blocked
        result = security.check_data_transfer("api_key = 'secret123'")
        self.assertFalse(result.allowed)
        self.assertEqual(result.category, DataCategory.RESTRICTED)

        # Sensitive should require authorization
        result = security.check_data_transfer("password = 'mypass'")
        self.assertFalse(result.allowed)  # Not in allowed categories
        print("✓ Security checks working correctly")

    async def test_10_list_accelerators(self):
        """Test 10: List available accelerators."""
        accelerators = await self.connector.list_available_accelerators()
        self.assertIsInstance(accelerators, list)
        self.assertIn("none", accelerators)
        print(f"✓ Available accelerators: {accelerators}")


# Import asyncio and tempfile at module level for the tests
import asyncio
import tempfile


if __name__ == "__main__":
    unittest.main()
