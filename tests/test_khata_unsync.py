# -*- coding: utf-8 -*-
from datetime import date
from odoo.tests.common import TransactionCase


class TestKhataUnsync(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.customer = cls.env['fabric.customer'].create({
            'name': 'Unsync Test Customer',
            'company_id': cls.company.id,
        })
        cls.other_customer = cls.env['fabric.customer'].create({
            'name': 'Second Cashout Customer',
            'company_id': cls.company.id,
        })

    def test_01_unsync_cashout_entry_turns_off_sync_for_that_line_only(self):
        """Unsyncing a Cash Out Khata entry keeps both Cash Out rows intact and turns Khata OFF only on that entry."""
        sheet = self.env['fabric.daily.sheet'].create({
            'date': date(2026, 12, 11),
            'company_id': self.company.id,
        })
        line1 = self.env['fabric.daily.cashout.line'].create({
            'sheet_id': sheet.id,
            'company_id': self.company.id,
            'customer_id': self.customer.id,
            'customer_name': self.customer.name,
            'note': 'Target Cashout Entry',
            'money': 500.0,
            'is_khata': True,
        })
        line2 = self.env['fabric.daily.cashout.line'].create({
            'sheet_id': sheet.id,
            'company_id': self.company.id,
            'customer_id': self.other_customer.id,
            'customer_name': self.other_customer.name,
            'note': 'Other Cashout Entry',
            'money': 300.0,
            'is_khata': True,
        })

        tx1 = line1.khata_transaction_id
        tx2 = line2.khata_transaction_id
        self.assertTrue(tx1 and tx1.is_cashout_synced and tx1.is_sheet_synced)
        self.assertTrue(tx2 and tx2.is_cashout_synced and tx2.is_sheet_synced)
        self.assertAlmostEqual(self.customer.total_sales, 500.0)
        self.assertAlmostEqual(sheet.total_cashout, 800.0)

        # Unsync first entry from customer's ledger
        res = tx1.action_unsync_transaction()
        self.assertEqual(res.get('tag'), 'reload')

        # Cashout entry in Daily Sales Sheet still exists, only its Khata Sync is OFF
        self.assertTrue(line1.exists())
        self.assertFalse(line1.is_khata)
        self.assertFalse(line1.khata_transaction_id)
        self.assertAlmostEqual(line1.money, 500.0)

        # Sibling cashout entry remains synced ON
        self.assertTrue(line2.exists())
        self.assertTrue(line2.is_khata)
        self.assertEqual(line2.khata_transaction_id, tx2)
        self.assertAlmostEqual(sheet.total_cashout, 800.0)

        # Unsynced Khata transaction is removed and customer totals updated
        self.assertFalse(tx1.exists())
        self.assertAlmostEqual(self.customer.total_sales, 0.0)
        self.assertAlmostEqual(self.customer.current_net_balance, 0.0)

    def test_02_manual_vs_cashin_sync_flags_and_form_action(self):
        """Manual entries stay non-synced (deletable) while Cash In synced entries show as sheet-synced."""
        manual_tx = self.env['fabric.khata.transaction'].create({
            'customer_id': self.customer.id,
            'company_id': self.company.id,
            'date': date(2026, 12, 11),
            'entry_type': 'udhaar',
            'particulars': 'Manual Udhaar',
            'payment_method': 'cash',
            'amount': 200.0,
        })
        self.assertFalse(manual_tx.is_sheet_synced)
        self.assertFalse(manual_tx.is_cashout_synced)
        self.assertFalse(manual_tx.is_cashin_synced)

        sheet = self.env['fabric.daily.sheet'].create({
            'date': date(2026, 12, 10),
            'company_id': self.company.id,
        })
        cashin_line = self.env['fabric.daily.cashin.line'].create({
            'sheet_id': sheet.id,
            'company_id': self.company.id,
            'customer_id': self.customer.id,
            'customer_name': self.customer.name,
            'note': 'Payment In',
            'money': 150.0,
            'is_khata': True,
        })
        cashin_tx = cashin_line.khata_transaction_id
        self.assertTrue(cashin_tx.is_cashin_synced and cashin_tx.is_sheet_synced)
        self.assertFalse(cashin_tx.is_cashout_synced)

        form_act = cashin_tx.with_context(from_khata_form=True).action_unsync_transaction()
        self.assertEqual(form_act.get('res_model'), 'fabric.customer')
        self.assertEqual(form_act.get('res_id'), self.customer.id)
        self.assertTrue(cashin_line.exists())
        self.assertFalse(cashin_line.is_khata)
        self.assertFalse(cashin_line.khata_transaction_id)
        self.assertAlmostEqual(self.customer.paid_amount, 0.0)

        manual_act = manual_tx.with_context(from_khata_form=True).action_delete_transaction()
        self.assertEqual(manual_act.get('res_model'), 'fabric.customer')
        self.assertFalse(manual_tx.exists())
        self.assertAlmostEqual(self.customer.total_sales, 0.0)

    def test_03_delete_customer_keeps_salesheet_entries_and_turns_khata_off(self):
        """Deleting a customer deletes Khata records only, keeps all Daily Sheet lines, and turns Khata sync OFF."""
        sheet = self.env['fabric.daily.sheet'].create({
            'date': date(2026, 12, 12),
            'company_id': self.company.id,
        })
        sale_line = self.env['fabric.daily.sale.line'].create({
            'sheet_id': sheet.id,
            'company_id': self.company.id,
            'customer_id': self.customer.id,
            'customer_name': self.customer.name,
            'item_name': 'Cotton Fabric',
            'qty': 10.0,
            'price_per_unit': 100.0,
            'total_price': 1000.0,
            'is_unpaid': True,
        })
        cashin_line = self.env['fabric.daily.cashin.line'].create({
            'sheet_id': sheet.id,
            'company_id': self.company.id,
            'customer_id': self.customer.id,
            'customer_name': self.customer.name,
            'note': 'Payment Received',
            'money': 400.0,
            'is_khata': True,
        })
        cashout_line = self.env['fabric.daily.cashout.line'].create({
            'sheet_id': sheet.id,
            'company_id': self.company.id,
            'customer_id': self.customer.id,
            'customer_name': self.customer.name,
            'note': 'Unpaid Sale: Cotton Fabric',
            'money': 1000.0,
            'is_khata': True,
        })
        sibling_cashout = self.env['fabric.daily.cashout.line'].create({
            'sheet_id': sheet.id,
            'company_id': self.company.id,
            'customer_id': self.other_customer.id,
            'customer_name': self.other_customer.name,
            'note': 'Sibling Cashout',
            'money': 250.0,
            'is_khata': True,
        })
        manual_tx = self.env['fabric.khata.transaction'].create({
            'customer_id': self.customer.id,
            'company_id': self.company.id,
            'date': date(2026, 12, 12),
            'entry_type': 'udhaar',
            'particulars': 'Old Balance',
            'payment_method': 'cash',
            'amount': 200.0,
        })

        tx_in = cashin_line.khata_transaction_id
        tx_out = cashout_line.khata_transaction_id
        sibling_tx = sibling_cashout.khata_transaction_id
        self.assertTrue(tx_in and tx_out and sibling_tx)

        # Delete the customer Khata account
        cust_id = self.customer.id
        cust_name = self.customer.name
        self.customer.action_delete_customer()

        # Customer and all of its Khata transactions are deleted
        self.assertFalse(self.env['fabric.customer'].browse(cust_id).exists())
        self.assertFalse(tx_in.exists())
        self.assertFalse(tx_out.exists())
        self.assertFalse(manual_tx.exists())

        # Daily Sales Sheet entries are NOT deleted; customer_name & totals remain intact
        self.assertTrue(sale_line.exists())
        self.assertFalse(sale_line.customer_id)
        self.assertEqual(sale_line.customer_name, cust_name)
        self.assertAlmostEqual(sale_line.total_price, 1000.0)
        self.assertTrue(sale_line.is_unpaid)

        self.assertTrue(cashin_line.exists())
        self.assertFalse(cashin_line.customer_id)
        self.assertEqual(cashin_line.customer_name, cust_name)
        self.assertFalse(cashin_line.is_khata)
        self.assertFalse(cashin_line.khata_transaction_id)
        self.assertAlmostEqual(cashin_line.money, 400.0)

        self.assertTrue(cashout_line.exists())
        self.assertFalse(cashout_line.customer_id)
        self.assertEqual(cashout_line.customer_name, cust_name)
        self.assertFalse(cashout_line.is_khata)
        self.assertFalse(cashout_line.khata_transaction_id)
        self.assertAlmostEqual(cashout_line.money, 1000.0)

        # Sheet totals remain untouched
        self.assertAlmostEqual(sheet.total_sale, 1000.0)
        self.assertAlmostEqual(sheet.total_cashin, 400.0)
        self.assertAlmostEqual(sheet.total_cashout, 1250.0)

        # Sibling customer's Khata sync remains ON
        self.assertTrue(sibling_cashout.exists())
        self.assertTrue(sibling_cashout.is_khata)
        self.assertEqual(sibling_cashout.khata_transaction_id, sibling_tx)
        self.assertTrue(sibling_tx.exists())

    def test_04_realtime_bus_notification_sent_on_record_changes(self):
        """Creating or updating Fabric ERP records queues a bus notification for auto-refresh."""
        last_bus = self.env['bus.bus'].sudo().search([], order='id desc', limit=1)
        last_id = last_bus.id if last_bus else 0

        cust = self.env['fabric.customer'].create({
            'name': 'Bus Test Customer',
            'company_id': self.company.id,
        })
        cust.write({'phone': '9999999999'})
        self.env.cr.precommit.run()

        new_bus = self.env['bus.bus'].sudo().search([
            ('id', '>', last_id),
            ('message', 'ilike', 'fabric_erp.data_changed'),
        ])
        self.assertTrue(new_bus)
        self.assertIn('fabric.customer', new_bus[-1].message)
