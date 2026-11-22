import unittest

from trading_agent.runner_surface import (
    ToolNotExposed,
    ToolSurface,
    read_only_surface,
)

READ_TOOLS = ("quote_stock_quote", "account_positions", "quote_history_kline")
ORDER_TOOLS = (
    "trading_order_place",
    "trading_order_cancel",
    "trading_order_replace",
    "sim_trade_input_order",
    "sim_trade_cancel_order",
    "sim_trade_modify_order",
    "crypto_account_create_order",
)


class SurfaceTests(unittest.TestCase):
    def test_only_allowlisted_tools_are_visible(self):
        surface = read_only_surface(READ_TOOLS)
        self.assertEqual(surface.tools, tuple(sorted(READ_TOOLS)))
        for name in READ_TOOLS:
            self.assertTrue(surface.exposes(name))
            surface.require(name)

    def test_every_order_tool_is_denied_at_runtime(self):
        surface = read_only_surface(READ_TOOLS)
        for name in ORDER_TOOLS:
            with self.subTest(tool=name):
                self.assertFalse(surface.exposes(name))
                with self.assertRaises(ToolNotExposed):
                    surface.require(name)

    def test_mutating_tools_cannot_be_added_to_the_read_only_surface(self):
        for name in ORDER_TOOLS:
            with self.subTest(tool=name):
                with self.assertRaises(ValueError):
                    read_only_surface(READ_TOOLS + (name,))

    def test_empty_surface_denies_everything(self):
        surface = ToolSurface(())
        with self.assertRaises(ToolNotExposed):
            surface.require("quote_stock_quote")

    def test_name_matching_is_exact(self):
        surface = read_only_surface(("quote_stock_quote",))
        with self.assertRaises(ToolNotExposed):
            surface.require("QUOTE_STOCK_QUOTE")
        with self.assertRaises(ToolNotExposed):
            surface.require("quote_stock_quote_v2")

    def test_permission_error_is_a_permission_error(self):
        surface = ToolSurface(())
        with self.assertRaises(PermissionError):
            surface.require("anything")

    def test_duplicates_and_whitespace_are_tolerated(self):
        surface = read_only_surface((" quote_stock_quote ", "quote_stock_quote"))
        self.assertEqual(surface.tools, ("quote_stock_quote",))
        surface.require("quote_stock_quote")

    def test_empty_names_are_rejected(self):
        with self.assertRaises(ValueError):
            ToolSurface(("",))
        with self.assertRaises(ValueError):
            read_only_surface(("",))
