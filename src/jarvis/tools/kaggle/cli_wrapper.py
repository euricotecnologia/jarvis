"""Kaggle CLI Wrapper - uses official kaggle CLI for notebook operations."""
from __future__ import annotations
import asyncio
import json
import os
import subprocess
from pathlib import Path
from dataclasses import dataclass


@dataclass
class KaggleCLIResult:
    """Result of a Kaggle CLI command."""
    success: bool
    stdout: str
    stderr: str
    returncode: int


class KaggleCLIError(Exception):
    """Raised when Kaggle CLI command fails."""
    def __init__(self, message: str, stderr: str = "", returncode: int = -1):
        self.stderr = stderr
        self.returncode = returncode
        super().__init__(message)


class KaggleCLIWrapper:
    """Wrapper for Kaggle CLI commands."""

    def __init__(self, timeout_seconds: float = 300.0):
        self.timeout_seconds = timeout_seconds
        self._check_cli_available()

    def _check_cli_available(self) -> None:
        """Verify kaggle CLI is installed and available."""
        try:
            result = subprocess.run(
                ["kaggle", "--version"],
                capture_output=True,
                text=True,
                timeout=10
            )
            if result.returncode != 0:
                raise KaggleCLIError(
                    f"Kaggle CLI not available: {result.stderr}",
                    stderr=result.stderr,
                    returncode=result.returncode
                )
        except FileNotFoundError:
            raise KaggleCLIError(
                "Kaggle CLI not found. Install with: pip install kaggle",
                returncode=-1
            )
        except subprocess.TimeoutExpired:
            raise KaggleCLIError("Kaggle CLI version check timed out", returncode=-1)

    def _get_env(self) -> dict[str, str]:
        """Get environment with Kaggle credentials."""
        env = os.environ.copy()
        # Ensure credentials are in environment for CLI
        if "KAGGLE_USERNAME" not in env or "KAGGLE_KEY" not in env:
            raise KaggleCLIError(
                "KAGGLE_USERNAME and KAGGLE_KEY environment variables must be set"
            )
        return env

    async def _run_command(self, args: list[str], cwd: Path | None = None) -> KaggleCLIResult:
        """Run a kaggle CLI command asynchronously."""
        cmd = ["kaggle"] + args
        env = self._get_env()

        try:
            process = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=str(cwd) if cwd else None,
                env=env
            )

            try:
                stdout, stderr = await asyncio.wait_for(
                    process.communicate(),
                    timeout=self.timeout_seconds
                )
            except TimeoutError:
                process.kill()
                await process.wait()
                raise KaggleCLIError(
                    f"Command timed out after {self.timeout_seconds}s: {' '.join(cmd)}",
                    returncode=-1
                )

            return KaggleCLIResult(
                success=process.returncode == 0,
                stdout=stdout.decode("utf-8", errors="replace") if stdout else "",
                stderr=stderr.decode("utf-8", errors="replace") if stderr else "",
                returncode=process.returncode or 0
            )

        except FileNotFoundError:
            raise KaggleCLIError("Kaggle CLI not found. Install with: pip install kaggle")
        except Exception as e:
            raise KaggleCLIError(f"Failed to run command: {e}")

    async def kernels_push(
        self,
        kernel_dir: Path,
        timeout_seconds: float | None = None
    ) -> KaggleCLIResult:
        """Push kernel to Kaggle using 'kaggle kernels push'."""
        args = ["kernels", "push", "-p", str(kernel_dir)]
        if timeout_seconds:
            # Override instance timeout
            return await self._run_command(args, cwd=kernel_dir)
        return await self._run_command(args, cwd=kernel_dir)

    async def kernels_pull(
        self,
        kernel_slug: str,
        destination: Path,
        timeout_seconds: float | None = None
    ) -> KaggleCLIResult:
        """Pull kernel from Kaggle using 'kaggle kernels pull'."""
        args = ["kernels", "pull", kernel_slug, "-p", str(destination)]
        return await self._run_command(args)

    async def kernels_output(
        self,
        kernel_slug: str,
        timeout_seconds: float | None = None
    ) -> KaggleCLIResult:
        """Get kernel output using 'kaggle kernels output'."""
        args = ["kernels", "output", kernel_slug]
        return await self._run_command(args)

    async def kernels_status(
        self,
        kernel_slug: str,
        timeout_seconds: float | None = None
    ) -> KaggleCLIResult:
        """Get kernel status using 'kaggle kernels status'."""
        args = ["kernels", "status", kernel_slug]
        return await self._run_command(args)

    async def kernels_files(
        self,
        kernel_slug: str,
        timeout_seconds: float | None = None
    ) -> KaggleCLIResult:
        """List kernel files using 'kaggle kernels files'."""
        args = ["kernels", "files", kernel_slug]
        return await self._run_command(args)

    async def kernels_initialize(
        self,
        kernel_dir: Path,
        title: str,
        instance_type: str = "cpu",
        accelerator: str = "none"
    ) -> None:
        """Initialize a kernel directory with kernel-metadata.json."""
        metadata = {
            "title": title,
            "id": f"{os.environ.get('KAGGLE_USERNAME', 'user')}/{kernel_dir.name}",
            "code_file": "main.py",
            "language": "python",
            "kernel_type": "script",
            "is_private": True,
            "enable_gpu": instance_type == "gpu",
            "enable_tpu": instance_type == "tpu",
            "enable_internet": True,
            "dataset_sources": [],
            "competition_sources": [],
            "kernel_sources": [],
            "model_sources": [],
        }

        # Write kernel-metadata.json
        metadata_path = kernel_dir / "kernel-metadata.json"
        with open(metadata_path, "w", encoding="utf-8") as f:
            json.dump(metadata, f, indent=2)

    async def create_kernel_files(
        self,
        kernel_dir: Path,
        spec: NotebookSpec
    ) -> None:
        """Create all kernel files (metadata, code, requirements) from spec."""

        # Create kernel-metadata.json
        await self.kernels_initialize(
            kernel_dir,
            title=spec.title,
            instance_type=spec.instance_type.value,
            accelerator=spec.accelerator.value
        )

        # Write main.py with the code
        code_path = kernel_dir / "main.py"
        with open(code_path, "w", encoding="utf-8") as f:
            f.write(spec.code)

        # Write requirements.txt if any
        if spec.requirements:
            req_path = kernel_dir / "requirements.txt"
            with open(req_path, "w", encoding="utf-8") as f:
                f.write("\n".join(spec.requirements))

        # Note: datasets are handled via metadata or by mounting in the kernel
        # For now, we document them in metadata but actual mounting is Kaggle-specific


async def get_kaggle_cli() -> KaggleCLIWrapper:
    """Factory to get KaggleCLIWrapper instance."""
    return KaggleCLIWrapper()
