# -*- coding: utf-8 -*-
import json
from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests.common import HttpCase, tagged


@tagged("post_install", "-at_install")
class TestFabricMultiCompany(HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Company = cls.env["res.company"]
        cls.company_a = cls.Company.create({"name": "Fabric Co A"})
        cls.company_b = cls.Company.create({"name": "Fabric Co B"})

        group_user = cls.env.ref("base.group_user")
        group_fabric_admin = cls.env.ref("fabric_erp.group_fabric_admin")

        cls.user_a = cls.env["res.users"].create(
            {
                "name": "Fabric User A",
                "login": "fabric_user_a_test",
                "password": "test_password_123",
                "company_id": cls.company_a.id,
                "company_ids": [Command.set([cls.company_a.id])],
                "groups_id": [Command.set([group_user.id, group_fabric_admin.id])],
            }
        )
        cls.user_b = cls.env["res.users"].create(
            {
                "name": "Fabric User B",
                "login": "fabric_user_b_test",
                "password": "test_password_123",
                "company_id": cls.company_b.id,
                "company_ids": [Command.set([cls.company_b.id])],
                "groups_id": [Command.set([group_user.id, group_fabric_admin.id])],
            }
        )
        cls.user_both = cls.env["res.users"].create(
            {
                "name": "Fabric User Both",
                "login": "fabric_user_both_test",
                "password": "test_password_123",
                "company_id": cls.company_a.id,
                "company_ids": [Command.set([cls.company_a.id, cls.company_b.id])],
                "groups_id": [Command.set([group_user.id, group_fabric_admin.id])],
            }
        )

    def _json_rpc(self, url, params=None):
        payload = {
            "jsonrpc": "2.0",
            "method": "call",
            "params": params or {},
            "id": 1,
        }
        resp = self.url_open(
            url,
            data=json.dumps(payload),
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertNotIn("error", data, msg=f"RPC {url} returned error: {data.get('error')}")
        return data.get("result")

    def test_01_orm_records_created_in_selected_company_only(self):
        unit_a = self.env["fabric.unit"].with_user(self.user_a).with_company(self.company_a).create(
            {"name": "Meter A", "code": "MA"}
        )
        cust_a = self.env["fabric.customer"].with_user(self.user_a).with_company(self.company_a).create(
            {"name": "Shared Name Shop"}
        )
        prod_a = self.env["fabric.product"].with_user(self.user_a).with_company(self.company_a).create(
            {"name": "Cotton Silk", "unit_id": unit_a.id, "price_per_unit": 250.0}
        )
        note_a = self.env["fabric.visit.note"].with_user(self.user_a).with_company(self.company_a).create(
            {"description": "Visit A", "amount": 500.0}
        )
        sheet_a = self.env["fabric.daily.sheet"].with_user(self.user_a).with_company(self.company_a).create(
            {
                "date": "2026-12-03",
                "sale_line_ids": [
                    Command.create(
                        {
                            "customer_id": cust_a.id,
                            "customer_name": cust_a.name,
                            "item_name": "Cotton Silk",
                            "qty": 5.0,
                            "price_per_unit": 250.0,
                            "total_price": 1250.0,
                        }
                    )
                ],
            }
        )

        # Verify every created record belongs strictly to Company A
        self.assertEqual(unit_a.company_id, self.company_a)
        self.assertEqual(cust_a.company_id, self.company_a)
        self.assertEqual(prod_a.company_id, self.company_a)
        self.assertEqual(note_a.company_id, self.company_a)
        self.assertEqual(sheet_a.company_id, self.company_a)
        self.assertEqual(sheet_a.sale_line_ids.company_id, self.company_a)
        self.assertEqual(sheet_a.sale_line_ids.product_id, prod_a)
        self.assertEqual(prod_a.stock_entry_ids.company_id, self.company_a)

        # User B cannot see any of Company A's records
        self.assertFalse(self.env["fabric.unit"].with_user(self.user_b).search([("id", "=", unit_a.id)]))
        self.assertFalse(self.env["fabric.customer"].with_user(self.user_b).search([("id", "=", cust_a.id)]))
        self.assertFalse(self.env["fabric.product"].with_user(self.user_b).search([("id", "=", prod_a.id)]))
        self.assertFalse(self.env["fabric.visit.note"].with_user(self.user_b).search([("id", "=", note_a.id)]))
        self.assertFalse(self.env["fabric.daily.sheet"].with_user(self.user_b).search([("id", "=", sheet_a.id)]))
        with self.assertRaises(AccessError):
            cust_a.with_user(self.user_b).read(["name"])

        # Company B creating same-named customer & sheet does not collide with Company A
        cust_b = self.env["fabric.customer"].with_user(self.user_b).with_company(self.company_b).create(
            {"name": "Shared Name Shop"}
        )
        sheet_b = self.env["fabric.daily.sheet"].with_user(self.user_b).with_company(self.company_b).create(
            {
                "date": "2026-12-03",
                "sale_line_ids": [
                    Command.create(
                        {
                            "customer_id": cust_b.id,
                            "customer_name": cust_b.name,
                            "item_name": "Cotton Silk",
                            "qty": 2.0,
                            "price_per_unit": 300.0,
                            "total_price": 600.0,
                        }
                    )
                ],
            }
        )
        # Company B's sale line must NOT link or deduct stock from Company A's product
        self.assertFalse(sheet_b.sale_line_ids.product_id)
        self.assertEqual(prod_a.quantity, -5.0)

        # Deleting Company B's same-named customer must NOT delete Company A's sale line
        cust_b.with_user(self.user_b).with_company(self.company_b).with_context(bypass_24h_restriction=True).unlink()
        self.assertTrue(sheet_a.sale_line_ids.exists())

    def test_02_controller_routes_isolate_by_selected_company(self):
        self.authenticate("fabric_user_both_test", "test_password_123")

        # Select Company A via cids cookie
        self.opener.cookies.set("cids", str(self.company_a.id))
        res_cust_a = self._json_rpc("/fabric_erp/create_customer", {"name": "Controller Cust"})
        self.assertEqual(res_cust_a["status"], "success")
        cust_a = self.env["fabric.customer"].sudo().browse(res_cust_a["id"])
        self.assertEqual(cust_a.company_id, self.company_a)

        res_prod_a = self._json_rpc("/fabric_erp/create_product", {"name": "Controller Silk", "unit": "Meter", "price": 120.0})
        self.assertEqual(res_prod_a["status"], "success")
        prod_a = self.env["fabric.product"].sudo().browse(res_prod_a["id"])
        self.assertEqual(prod_a.company_id, self.company_a)

        res_note_a = self._json_rpc(
            "/fabric_erp/add_temp_visit_note",
            {"description": "Company A Visit", "amount": 900.0, "is_credited": False},
        )
        self.assertEqual(res_note_a["status"], "success")

        res_save_a = self._json_rpc(
            "/fabric_erp/save_daily_sheet",
            {
                "date_str": "2026-12-03",
                "last_balance": 100.0,
                "sale_lines": [
                    {
                        "customer_name": "Controller Cust",
                        "item_name": "Controller Silk",
                        "roll_qty": 1,
                        "qty": 10,
                        "unit": "Meter",
                        "price": 120.0,
                        "total": 1200.0,
                    }
                ],
                "cashin_lines": [],
                "cashout_lines": [],
                "shopexp_lines": [],
                "homeexp_lines": [],
            },
        )
        self.assertEqual(res_save_a["status"], "success")
        sheet_a = self.env["fabric.daily.sheet"].sudo().browse(res_save_a["sheet_id"])
        self.assertEqual(sheet_a.company_id, self.company_a)

        # Switch selected company to Company B via cids cookie
        self.opener.cookies.set("cids", str(self.company_b.id))

        # Company B must NOT see Company A's customers, products, visit notes, or daily sheet
        self.assertEqual(self._json_rpc("/fabric_erp/get_customers"), [])
        self.assertEqual(self._json_rpc("/fabric_erp/get_products"), [])
        self.assertEqual(self._json_rpc("/fabric_erp/get_temp_visit_notes"), [])
        sheet_b_data = self._json_rpc("/fabric_erp/get_daily_sheet_by_date", {"date_str": "2026-12-03"})
        self.assertFalse(sheet_b_data["exists"])

        dash_b = self._json_rpc("/fabric_erp/dashboard_data", {"filter_type": "date", "date_val": "2026-12-03"})
        self.assertEqual(dash_b["todays_sales"], 0.0)
        self.assertEqual(dash_b["bills_count"], 0)

        # Creating same-named customer in Company B creates a distinct Company B record
        res_cust_b = self._json_rpc("/fabric_erp/create_customer", {"name": "Controller Cust"})
        self.assertNotEqual(res_cust_b["id"], res_cust_a["id"])
        cust_b = self.env["fabric.customer"].sudo().browse(res_cust_b["id"])
        self.assertEqual(cust_b.company_id, self.company_b)

        # Company B's units are seeded specifically in Company B
        units_b = self._json_rpc("/fabric_erp/get_units")
        self.assertTrue(units_b)
        unit_b_recs = self.env["fabric.unit"].sudo().browse([u["id"] for u in units_b])
        self.assertEqual(set(unit_b_recs.mapped("company_id").ids), {self.company_b.id})
