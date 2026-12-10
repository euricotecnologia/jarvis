import unittest
from jarvis.tools.registry import tool_registry, build_tools
from jarvis.config import AgentConfig


class KaggleToolsRegistrationTests(unittest.TestCase):
    def test_kaggle_tools_registered(self):
        """Test that Kaggle tools are registered in the registry."""
        self.assertTrue(tool_registry.has("kaggle_executar_codigo"))
        self.assertTrue(tool_registry.has("kaggle_whisper"))
        self.assertTrue(tool_registry.has("kaggle_processar_dados"))
        self.assertTrue(tool_registry.has("kaggle_verificar_recursos"))
        self.assertTrue(tool_registry.has("kaggle_listar_notebooks"))

    def test_kaggle_tools_conditional_on_config(self):
        """Test that Kaggle tools are only enabled when config.kaggle is True."""
        # Without kaggle enabled
        config = AgentConfig()
        tools = build_tools(config)
        kaggle_tools = [t for t in tools if t.name.startswith("kaggle_")]
        self.assertEqual(len(kaggle_tools), 0)

        # With kaggle enabled
        config = AgentConfig(kaggle=True)
        tools = build_tools(config)
        kaggle_tools = [t for t in tools if t.name.startswith("kaggle_")]
        self.assertEqual(len(kaggle_tools), 5)


if __name__ == "__main__":
    unittest.main()
