"""
Testes de segurança para as correções de vulnerabilidades:
1. Command Injection em code_assistant.py (ExecutarTestesLocais)
2. Path Traversal e confinamento de leitura em context.py
"""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from jarvis.tools.code_assistant import (
    ExecutarTestesLocais,
    _parse_test_command,
    _validate_test_command,
    _validate_no_path_traversal,
    get_allowed_test_commands,
)
from jarvis.tools.context import (
    ToolContext,
    _validate_path_confinement,
    _PATH_TRAVERSAL,
    _is_system_path,
)
from jarvis.config import AgentConfig


class TestCommandInjectionFix(unittest.IsolatedAsyncioTestCase):
    """Testes para a correção de Command Injection no ExecutarTestesLocais."""

    def setUp(self) -> None:
        self.config = AgentConfig(enabled=True, filesystem_write=True)
        self.ctx = ToolContext(config=self.config)

    def test_parse_test_command_basic(self) -> None:
        """Testa parse de comando simples."""
        exe, args = _parse_test_command("pytest tests/")
        self.assertEqual(exe, "pytest")
        self.assertEqual(args, ["tests/"])

    def test_parse_test_command_with_quotes(self) -> None:
        """Testa parse com aspas. No Windows shlex preserva aspas com posix=False."""
        exe, args = _parse_test_command('pytest "tests/my test.py"')
        self.assertEqual(exe, "pytest")
        # No Windows, shlex.split(posix=False) mantém as aspas
        # O importante é que o comando seja parseado corretamente
        self.assertIn("my test.py", args[0])

    def test_parse_test_command_python_module(self) -> None:
        """Testa parse de python -m unittest."""
        exe, args = _parse_test_command("python -m unittest discover tests")
        self.assertEqual(exe, "python")
        self.assertEqual(args, ["-m", "unittest", "discover", "tests"])

    def test_validate_test_command_allowed_pytest(self) -> None:
        """Testa validação de pytest permitido."""
        with tempfile.TemporaryDirectory() as tmpdir:
            valid, error = _validate_test_command("pytest", ["tests/test_api.py"], Path(tmpdir))
            self.assertTrue(valid)
            self.assertIsNone(error)

    def test_validate_test_command_allowed_npm(self) -> None:
        """Testa validação de npm test permitido."""
        with tempfile.TemporaryDirectory() as tmpdir:
            valid, error = _validate_test_command("npm", ["test"], Path(tmpdir))
            self.assertTrue(valid)
            self.assertIsNone(error)

    def test_validate_test_command_allowed_cargo(self) -> None:
        """Testa validação de cargo test permitido."""
        with tempfile.TemporaryDirectory() as tmpdir:
            valid, error = _validate_test_command("cargo", ["test"], Path(tmpdir))
            self.assertTrue(valid)
            self.assertIsNone(error)

    def test_validate_test_command_allowed_go(self) -> None:
        """Testa validação de go test permitido."""
        with tempfile.TemporaryDirectory() as tmpdir:
            valid, error = _validate_test_command("go", ["test", "./..."], Path(tmpdir))
            self.assertTrue(valid)
            self.assertIsNone(error)

    def test_validate_test_command_blocked_rm(self) -> None:
        """Testa que rm é bloqueado (não está na allowlist)."""
        with tempfile.TemporaryDirectory() as tmpdir:
            valid, error = _validate_test_command("rm", ["-rf", "/"], Path(tmpdir))
            self.assertFalse(valid)
            self.assertIn("não está na lista de permitidos", error)

    def test_validate_test_command_blocked_sh(self) -> None:
        """Testa que sh/bash é bloqueado."""
        with tempfile.TemporaryDirectory() as tmpdir:
            valid, error = _validate_test_command("sh", ["-c", "rm -rf /"], Path(tmpdir))
            self.assertFalse(valid)
            self.assertIn("não está na lista de permitidos", error)

    def test_validate_test_command_blocked_powershell(self) -> None:
        """Testa que powershell é bloqueado."""
        with tempfile.TemporaryDirectory() as tmpdir:
            valid, error = _validate_test_command(
                "powershell", ["-Command", "Get-Process"], Path(tmpdir)
            )
            self.assertFalse(valid)
            self.assertIn("não está na lista de permitidos", error)

    def test_validate_test_command_path_traversal_blocked(self) -> None:
        """Testa que path traversal é bloqueado nos argumentos."""
        with tempfile.TemporaryDirectory() as tmpdir:
            valid, error = _validate_test_command("pytest", ["../../../etc/passwd"], Path(tmpdir))
            self.assertFalse(valid)
            self.assertIn("path traversal", error.lower())

    def test_validate_test_command_absolute_system_path_blocked(self) -> None:
        """Testa que paths absolutos para system dirs são bloqueados."""
        with tempfile.TemporaryDirectory() as tmpdir:
            valid, error = _validate_test_command(
                "pytest", ["C:/Windows/System32/config/SAM"], Path(tmpdir)
            )
            self.assertFalse(valid)
            self.assertIn("sistema", error.lower())

    def test_validate_test_command_args_outside_cwd_blocked(self) -> None:
        """Testa que argumentos tentando escapar do CWD são bloqueados."""
        with tempfile.TemporaryDirectory() as tmpdir:
            cwd = Path(tmpdir)
            # Tenta acessar arquivo fora do CWD via path relativo
            valid, error = _validate_test_command("pytest", ["../outside/file.txt"], cwd)
            self.assertFalse(valid)
            # Pode ser detectado como path traversal OU fora da pasta - ambos são seguros
            self.assertTrue(
                "fora da pasta de trabalho" in error or "path traversal" in error.lower(),
                f"Erro inesperado: {error}",
            )

    def test_allowed_test_commands_list(self) -> None:
        """Verifica que a lista de comandos permitidos está correta."""
        allowed = get_allowed_test_commands()
        expected = ["cargo", "go", "jest", "npm", "pytest", "python", "python3", "vitest"]
        self.assertEqual(set(allowed), set(expected))

    def test_validate_no_path_traversal_detects_double_dot(self) -> None:
        """Testa detecção de .. nos argumentos."""
        valid, error = _validate_no_path_traversal(["test", "../escape"])
        self.assertFalse(valid)
        self.assertIn("path traversal", error.lower())

    def test_validate_no_path_traversal_detects_tilde(self) -> None:
        """Testa detecção de ~ nos argumentos."""
        valid, error = _validate_no_path_traversal(["test", "~/secret"])
        self.assertFalse(valid)
        self.assertIn("path traversal", error.lower())

    def test_validate_no_path_traversal_allows_normal_paths(self) -> None:
        """Testa que paths normais são permitidos."""
        with tempfile.TemporaryDirectory() as tmpdir:
            valid, error = _validate_no_path_traversal(["tests/test_file.py"], Path(tmpdir))
            self.assertTrue(valid)
            self.assertIsNone(error)


class TestReadPathConfinement(unittest.TestCase):
    """Testes para o confinamento de leitura em context.py."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.mkdtemp()
        self.allowed_root = Path(self.temp_dir).resolve()

    def test_validate_path_confinement_within_root(self) -> None:
        """Testa que paths dentro do root são permitidos."""
        test_file = self.allowed_root / "subdir" / "file.txt"
        test_file.parent.mkdir(parents=True, exist_ok=True)
        test_file.write_text("test")

        valid, error = _validate_path_confinement(test_file, [self.allowed_root])
        self.assertTrue(valid)
        self.assertIsNone(error)

    def test_validate_path_confinement_outside_root_blocked(self) -> None:
        """Testa que paths fora do root são bloqueados."""
        outside_file = Path("C:/Windows/System32/config/SAM")
        valid, error = _validate_path_confinement(outside_file, [self.allowed_root])
        self.assertFalse(valid)
        self.assertIn("fora dos diretórios permitidos", error)

    def test_validate_path_confinement_system_dir_blocked(self) -> None:
        """Testa que diretórios de sistema são bloqueados."""
        system_dir = Path("C:/Windows/System32")
        valid, error = _validate_path_confinement(system_dir, [self.allowed_root])
        self.assertFalse(valid)
        # Verificação de "dentro do root" acontece primeiro (defesa em profundidade)
        # Então a mensagem será "fora dos diretórios permitidos" - ainda é seguro
        self.assertTrue(
            "sistema" in error.lower() or "fora dos diretórios permitidos" in error.lower(),
            f"Erro inesperado: {error}",
        )

    def test_validate_path_confinement_path_traversal_blocked(self) -> None:
        """Testa que path traversal no path resolvido é bloqueado."""
        # Cria um path com .. que resolve para fora do root permitido
        traversal_path = self.allowed_root / "subdir" / ".." / ".." / "windows" / "system32"
        valid, error = _validate_path_confinement(traversal_path, [self.allowed_root])
        # Deve ser bloqueado (fora do root OU path traversal OU system dir - qualquer um é seguro)
        self.assertFalse(valid, f"Deveria ser bloqueado, mas foi permitido: {error}")

    def test_path_traversal_regex_detects_patterns(self) -> None:
        """Testa que o regex de path traversal detecta padrões conhecidos."""
        test_cases = [
            "../etc/passwd",
            "..\\windows\\system32",
            "foo/../../bar",
            "~/secret",
            "/../etc/passwd",
        ]
        for case in test_cases:
            self.assertTrue(_PATH_TRAVERSAL.search(case), f"Should detect: {case}")

    def test_path_traversal_regex_allows_normal(self) -> None:
        """Testa que paths normais não são flagged."""
        normal_cases = [
            "tests/test.py",
            "subdir/file.txt",
            "./relative",
            "normal_path",
        ]
        for case in normal_cases:
            self.assertFalse(_PATH_TRAVERSAL.search(case), f"Should not flag: {case}")

    def test_is_system_path_detects_windows_dirs(self) -> None:
        """Testa detecção de diretórios de sistema Windows."""
        system_paths = [
            "C:/Windows/System32/cmd.exe",
            "C:\\Windows\\System32\\config\\SAM",
            "C:/Program Files/App/file.dll",
            "C:\\Program Files (x86)\\App\\file.exe",
        ]
        for path in system_paths:
            self.assertTrue(_is_system_path(path), f"Should detect system path: {path}")

    def test_is_system_path_allows_user_dirs(self) -> None:
        """Testa que diretórios de usuário são permitidos."""
        user_paths = [
            "C:/Users/user/Documents/file.txt",
            "C:/Users/user/Projects/code.py",
            "/home/user/project/file.py",
            "/tmp/temp_file.txt",
        ]
        for path in user_paths:
            self.assertFalse(_is_system_path(path), f"Should not flag user path: {path}")


class TestContextResolveReadable(unittest.IsolatedAsyncioTestCase):
    """Testes de integração para resolve_readable com confinamento."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.mkdtemp()
        self.config = AgentConfig(
            enabled=True,
            filesystem_read=True,
            filesystem_write=True,
            allowed_roots=(self.temp_dir,),
        )
        self.ctx = ToolContext(config=self.config)

    async def test_resolve_readable_within_allowed_root(self) -> None:
        """Testa leitura dentro do root permitido."""
        test_file = Path(self.temp_dir) / "test.txt"
        test_file.write_text("hello")
        resolved = self.ctx.resolve_readable(str(test_file))
        self.assertEqual(resolved, test_file.resolve())

    async def test_resolve_readable_outside_allowed_root_blocked(self) -> None:
        """Testa que leitura fora do root é bloqueada."""
        from jarvis.errors import PermissionDenied

        with self.assertRaises(PermissionDenied) as cm:
            self.ctx.resolve_readable("C:/Windows/System32/drivers/etc/hosts")
        self.assertIn("fora dos diretórios permitidos", str(cm.exception))

    async def test_resolve_readable_system_dir_blocked(self) -> None:
        """Testa que diretório de sistema é bloqueado na leitura."""
        from jarvis.errors import PermissionDenied

        with self.assertRaises(PermissionDenied) as cm:
            self.ctx.resolve_readable("C:/Windows/System32")
        # Verificação de "dentro do root" acontece primeiro (defesa em profundidade)
        self.assertTrue(
            "sistema" in str(cm.exception).lower()
            or "fora dos diretórios permitidos" in str(cm.exception).lower(),
            f"Erro inesperado: {cm.exception}",
        )

    async def test_resolve_readable_path_traversal_blocked(self) -> None:
        """Testa que path traversal é bloqueado na leitura."""
        from jarvis.errors import PermissionDenied

        # Tenta escapar via path traversal
        with self.assertRaises(PermissionDenied) as cm:
            self.ctx.resolve_readable("../../../etc/passwd")
        self.assertTrue(
            "path traversal" in str(cm.exception).lower()
            or "fora dos diretórios permitidos" in str(cm.exception)
        )


class TestExecutarTestesLocaisIntegration(unittest.IsolatedAsyncioTestCase):
    """Testes de integração para ExecutarTestesLocais."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.mkdtemp()
        self.config = AgentConfig(
            enabled=True,
            filesystem_read=True,
            filesystem_write=True,
            allowed_roots=(self.temp_dir,),
        )
        self.ctx = ToolContext(config=self.config)

    @patch("jarvis.tools.code_assistant.create_sandbox_executor")
    async def test_executar_testes_locais_allowed_command(
        self, mock_create_executor: MagicMock
    ) -> None:
        """Testa execução de comando permitido."""
        # Mock do executor
        mock_executor = MagicMock()
        mock_result = MagicMock()
        mock_result.returncode = 0
        mock_result.stdout = "test passed"
        mock_result.stderr = ""
        mock_result.execution_ms = 100
        mock_result.peak_memory_mb = 50
        mock_executor.execute.return_value = mock_result
        mock_create_executor.return_value = mock_executor

        tool = ExecutarTestesLocais()
        result = await tool.execute(
            {"caminho_projeto": self.temp_dir, "comando_customizado": "pytest tests/"}, self.ctx
        )
        self.assertTrue(result.ok)
        mock_executor.execute.assert_called_once()

    @patch("jarvis.tools.code_assistant.create_sandbox_executor")
    async def test_executar_testes_locais_blocked_command(
        self, mock_create_executor: MagicMock
    ) -> None:
        """Testa que comando não permitido é rejeitado antes do sandbox."""
        tool = ExecutarTestesLocais()
        result = await tool.execute(
            {"caminho_projeto": self.temp_dir, "comando_customizado": "rm -rf /"}, self.ctx
        )
        self.assertFalse(result.ok)
        self.assertIn("não está na lista de permitidos", result.content)
        mock_create_executor.assert_not_called()

    @patch("jarvis.tools.code_assistant.create_sandbox_executor")
    async def test_executar_testes_locais_shell_injection_blocked(
        self, mock_create_executor: MagicMock
    ) -> None:
        """Testa que injeção de shell é bloqueada."""
        tool = ExecutarTestesLocais()
        # Tenta injetar comando via metacaracteres
        result = await tool.execute(
            {"caminho_projeto": self.temp_dir, "comando_customizado": "pytest tests/; rm -rf /"},
            self.ctx,
        )
        # Deve falhar na validação de argumentos (não corresponde ao padrão)
        self.assertFalse(result.ok)
        mock_create_executor.assert_not_called()


if __name__ == "__main__":
    unittest.main()
