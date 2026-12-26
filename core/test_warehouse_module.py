import threading
from datetime import timedelta
from unittest import skipUnless
from unittest.mock import patch

from django.contrib.auth.models import User
from django.db import connection
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from core.models import Membership, Station, StationTask, StationTaskCompletion
from core.task_board import task_day
from core.warehouse_models import ItemBatch, MedicalItem, StockItem, StockMovement, StorageLocation


class WarehouseModuleTests(TestCase):
    def setUp(self):
        self.station = Station.objects.create(
            name="Rettungswache Test Lager",
            slug="rw-test-lager",
            warehouse_enabled=True,
        )
        self.user = User.objects.create_user(
            username="notfallsani_lager",
            first_name="Lisa",
            last_name="Muster",
            password="testpassword123",
        )
        self.membership = Membership.objects.create(
            user=self.user,
            station=self.station,
            role=Membership.Role.SHIFT_LEAD,
            is_active=True,
        )
        self.client.force_login(self.user)

        self.central_loc = StorageLocation.objects.create(
            station=self.station,
            slug="hauptlager-test",
            name="Zentrallager",
            kind=StorageLocation.Kind.CENTRAL,
        )
        self.vehicle_loc = StorageLocation.objects.create(
            station=self.station,
            slug="rtw-01-test",
            name="RTW 01 Schrank",
            kind=StorageLocation.Kind.VEHICLE,
        )

        today = timezone.localdate()
        # Kühlpflichtiges Medikament mit Out-of-Fridge Regel (Rocuronium)
        self.item_rocuronium = MedicalItem.objects.create(
            station=self.station,
            slug="rocuronium-10mg",
            name="Rocuronium 10 mg/ml (5x5ml)",
            category=MedicalItem.Category.MEDICATION,
            unit=MedicalItem.Unit.AMPOULE,
            pzn="01234567",
            min_stock=5,
            target_stock=15,
            requires_cooling=True,
            room_temp_max_days=84,  # 12 Wochen
        )

        # Normale Charge (noch ungeöffnet im Kühlschrank)
        self.batch_1 = ItemBatch.objects.create(
            item=self.item_rocuronium,
            station=self.station,
            batch_number="LOT-2026-A",
            manufacturer_exp_date=today + timedelta(days=365),  # 1 Jahr
        )
        self.stock_1 = StockItem.objects.create(
            station=self.station,
            item=self.item_rocuronium,
            batch=self.batch_1,
            location=self.central_loc,
            quantity=10,
        )

    def test_dynamic_out_of_fridge_calculation(self):
        today = timezone.localdate()
        # Vor Entnahme: MHD = Hersteller-MHD (365 Tage)
        self.assertEqual(self.batch_1.effective_date, today + timedelta(days=365))

        # Nun wird die Charge auf den RTW entnommen (Kühlkette unterbrochen)
        self.batch_1.out_of_fridge_date = today
        self.batch_1.save()

        # Dynamisches MHD muss nun genau today + 84 Tage (12 Wochen) sein!
        self.assertEqual(self.batch_1.effective_date, today + timedelta(days=84))
        self.assertEqual(self.batch_1.calculated_exp_date, today + timedelta(days=84))

    def test_fefo_urgency_levels(self):
        today = timezone.localdate()

        # 1. OK Level (> 90 Tage)
        self.assertEqual(self.batch_1.urgency["level"], "ok")

        # 2. Warning Level (45 Tage)
        self.batch_1.manufacturer_exp_date = today + timedelta(days=45)
        self.batch_1.save()
        self.assertEqual(self.batch_1.urgency["level"], "warning")

        # 3. Critical Level (15 Tage)
        self.batch_1.manufacturer_exp_date = today + timedelta(days=15)
        self.batch_1.save()
        self.assertEqual(self.batch_1.urgency["level"], "critical")

        # 4. Overdue Level (-3 Tage)
        self.batch_1.manufacturer_exp_date = today - timedelta(days=3)
        self.batch_1.save()
        self.assertEqual(self.batch_1.urgency["level"], "overdue")

        # 5. Recalled Level
        self.batch_1.is_recalled = True
        self.batch_1.save()
        self.assertEqual(self.batch_1.urgency["level"], "recalled")

    def test_stock_transfer_between_locations(self):
        resp = self.client.post(
            reverse("warehouse_stock_transfer", args=[self.batch_1.id]),
            data={
                "source_location": self.central_loc.id,
                "target_location": self.vehicle_loc.id,
                "quantity": 4,
                "mark_out_of_fridge": "on",
                "note": "Aufrüstung RTW",
            },
        )
        self.assertEqual(resp.status_code, 302)

        # Zentrallager muss jetzt 6 haben, RTW 4
        self.stock_1.refresh_from_db()
        self.assertEqual(self.stock_1.quantity, 6)

        rtw_stock = StockItem.objects.filter(batch=self.batch_1, location=self.vehicle_loc).first()
        self.assertIsNotNone(rtw_stock)
        self.assertEqual(rtw_stock.quantity, 4)

        # Audit-Journal prüfen
        mvmnt = StockMovement.objects.filter(batch=self.batch_1, kind=StockMovement.Kind.TRANSFER).first()
        self.assertIsNotNone(mvmnt)
        self.assertEqual(mvmnt.quantity, 4)
        self.assertEqual(mvmnt.source_location, self.central_loc)
        self.assertEqual(mvmnt.target_location, self.vehicle_loc)

    def test_stock_consume_decrements_quantity(self):
        resp = self.client.post(
            reverse("warehouse_stock_consume", args=[self.batch_1.id]),
            data={
                "location_id": self.central_loc.id,
                "quantity": 2,
                "reason": "Notfall-Narkose Patient",
            },
        )
        self.assertEqual(resp.status_code, 302)
        self.stock_1.refresh_from_db()
        self.assertEqual(self.stock_1.quantity, 8)

        mvmnt = StockMovement.objects.filter(batch=self.batch_1, kind=StockMovement.Kind.OUTBOUND).first()
        self.assertIsNotNone(mvmnt)
        self.assertEqual(mvmnt.quantity, 2)

    def test_batch_recall_quarantines_and_locks(self):
        resp = self.client.post(
            reverse("warehouse_batch_recall"),
            data={
                "batch_number": "LOT-2026-A",
                "reason": "BfArM-Recall vom 22.10. Wirkstoffgehalt abweichend",
            },
        )
        self.assertEqual(resp.status_code, 302)

        self.batch_1.refresh_from_db()
        self.assertTrue(self.batch_1.is_recalled)
        self.assertIn("BfArM-Recall", self.batch_1.recall_reason)

    def test_views_render(self):
        # Dashboard
        resp = self.client.get(reverse("warehouse_dashboard"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Rocuronium")

        # Detail view
        resp_detail = self.client.get(reverse("warehouse_item_detail", args=[self.item_rocuronium.slug]))
        self.assertEqual(resp_detail.status_code, 200)
        self.assertContains(resp_detail, "LOT-2026-A")

        # CSV Export
        resp_csv = self.client.get(reverse("warehouse_export_fefo"))
        self.assertEqual(resp_csv.status_code, 200)
        self.assertIn("text/csv", resp_csv["Content-Type"])
        self.assertIn("LOT-2026-A", resp_csv.content.decode("utf-8-sig"))

    def test_reorder_proposal_and_task_generation(self):
        # Reduce stock below min_stock (min_stock=5, target_stock=15)
        self.stock_1.quantity = 2
        self.stock_1.save()

        # 1. GET Proposal view
        resp = self.client.get(reverse("warehouse_reorder_proposal"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Rocuronium")
        self.assertContains(resp, "13")  # Suggested order qty: 15 - 2 = 13

        # 2. Export CSV
        resp_csv = self.client.get(reverse("warehouse_reorder_proposal") + "?export=csv")
        self.assertEqual(resp_csv.status_code, 200)
        self.assertIn("text/csv", resp_csv["Content-Type"])
        self.assertIn("Rocuronium", resp_csv.content.decode("utf-8-sig"))

        # 3. POST to create StationTask in Wachbuch
        resp_post = self.client.post(
            reverse("warehouse_reorder_proposal"),
            data={"create_task": "1"},
            follow=True,
        )
        self.assertEqual(resp_post.status_code, 200)
        task = StationTask.objects.filter(station=self.station, band=StationTask.Band.EXTRA).first()
        self.assertIsNotNone(task)
        self.assertIn("Apotheken-Bestellung", task.title)
        self.assertIn("1 Artikel", task.title)

    def test_member_cannot_create_reorder_task(self):
        self.stock_1.quantity = 2
        self.stock_1.save()
        self.assertContains(self.client.get(reverse("warehouse_reorder_proposal")), 'value="create_task"')
        self.membership.role = Membership.Role.MEMBER
        self.membership.save(update_fields=["role"])
        page = self.client.get(reverse("warehouse_reorder_proposal"))
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, 'value="create_task"')
        for data in ({"action": "create_task"}, {"create_task": "1"}):
            with self.subTest(data=data):
                response = self.client.post(reverse("warehouse_reorder_proposal"), data)
                self.assertEqual(response.status_code, 403)
        self.assertFalse(StationTask.objects.filter(station=self.station).exists())
        self.assertFalse(StockMovement.objects.exists())

    def test_express_transfer_by_barcode(self):
        # 1-Scan Express transfer from central to vehicle
        resp = self.client.post(
            reverse("warehouse_express_transfer"),
            data={
                "target_location_slug": self.vehicle_loc.slug,
                "barcode": "LOT-2026-A",
                "quantity": "3",
            },
            follow=True,
        )
        self.assertEqual(resp.status_code, 200)

        # Central was 10 -> now 7
        self.stock_1.refresh_from_db()
        self.assertEqual(self.stock_1.quantity, 7)

        # Vehicle location has 3
        veh_stock = StockItem.objects.filter(location=self.vehicle_loc, batch=self.batch_1).first()
        self.assertIsNotNone(veh_stock)
        self.assertEqual(veh_stock.quantity, 3)

        # Since Rocuronium requires cooling and vehicle location is not cold storage, out_of_fridge_date should be set
        self.batch_1.refresh_from_db()
        self.assertIsNotNone(self.batch_1.out_of_fridge_date)

    def test_express_transfer_cannot_create_stock_when_source_is_short(self):
        self.client.post(
            reverse("warehouse_express_transfer"),
            {
                "target_location_slug": self.vehicle_loc.slug,
                "batch_id": self.batch_1.pk,
                "quantity": self.stock_1.quantity + 1,
            },
        )
        self.assertEqual(self.item_rocuronium.total_stock, self.stock_1.quantity)
        self.assertFalse(self.batch_1.stock_items.filter(location=self.vehicle_loc).exists())
        self.assertFalse(self.batch_1.movements.exists())

    def test_recalled_batch_cannot_be_issued_to_vehicle(self):
        self.batch_1.is_recalled = True
        self.batch_1.save()
        self.client.post(
            reverse("warehouse_stock_transfer", args=[self.batch_1.pk]),
            {
                "source_location": self.central_loc.pk,
                "target_location": self.vehicle_loc.pk,
                "quantity": 1,
            },
        )
        self.assertFalse(self.batch_1.stock_items.filter(location=self.vehicle_loc).exists())
        self.assertFalse(self.batch_1.movements.exists())

    def test_recalled_batch_cannot_be_booked_as_regular_consumption(self):
        self.batch_1.is_recalled = True
        self.batch_1.save()
        self.client.post(
            reverse("warehouse_stock_consume", args=[self.batch_1.pk]),
            {
                "location_id": self.central_loc.pk,
                "quantity": 1,
            },
        )
        self.stock_1.refresh_from_db()
        self.assertEqual(self.stock_1.quantity, 10)
        self.assertFalse(self.batch_1.movements.exists())

    def test_invalid_consumption_quantity_is_rejected_without_server_error(self):
        response = self.client.post(
            reverse("warehouse_stock_consume", args=[self.batch_1.pk]),
            {
                "location_id": self.central_loc.pk,
                "quantity": "keine Zahl",
            },
        )
        self.assertIn(response.status_code, (302, 400, 422))
        self.stock_1.refresh_from_db()
        self.assertEqual(self.stock_1.quantity, 10)
        self.assertFalse(self.batch_1.movements.exists())

    def test_invalid_transfers_leave_stock_and_cooling_unchanged(self):
        other = Station.objects.create(name="Andere Wache", slug="andere-wache")
        foreign = StorageLocation.objects.create(station=other, name="Schrank", slug="schrank")
        for source, target, quantity in (
            (self.central_loc, self.central_loc, 1),
            (self.central_loc, self.vehicle_loc, 11),
            (self.vehicle_loc, self.central_loc, 1),
            (self.central_loc, self.vehicle_loc, 0),
            (self.central_loc, foreign, 1),
        ):
            with self.subTest(source=source, target=target, quantity=quantity):
                response = self.client.post(
                    reverse("warehouse_stock_transfer", args=[self.batch_1.pk]),
                    {
                        "source_location": source.pk,
                        "target_location": target.pk,
                        "quantity": quantity,
                        "mark_out_of_fridge": "on",
                    },
                )
                self.assertRedirects(
                    response,
                    reverse("warehouse_item_detail", args=[self.item_rocuronium.slug]),
                    fetch_redirect_response=False,
                )
                self.batch_1.refresh_from_db()
                self.assertIsNone(self.batch_1.out_of_fridge_date)
                self.assertEqual(
                    list(self.batch_1.stock_items.values_list("location", "quantity")), [(self.central_loc.pk, 10)]
                )
                self.assertFalse(self.batch_1.movements.exists())

    def test_full_transfer_then_discard_only_removes_actual_stock(self):
        self.client.post(
            reverse("warehouse_stock_transfer", args=[self.batch_1.pk]),
            {
                "source_location": self.central_loc.pk,
                "target_location": self.vehicle_loc.pk,
                "quantity": 10,
            },
        )
        self.assertEqual(self.batch_1.stock_items.get().location, self.vehicle_loc)
        consume = reverse("warehouse_stock_consume", args=[self.batch_1.pk])
        self.client.post(consume, {"location_id": self.vehicle_loc.pk, "quantity": 11})
        self.assertEqual(self.batch_1.stock_items.get().quantity, 10)
        self.client.post(consume, {"location_id": self.vehicle_loc.pk, "quantity": 10, "is_discard": "1"})
        self.assertFalse(self.batch_1.stock_items.exists())
        self.assertEqual(
            list(self.batch_1.movements.order_by("pk").values_list("kind", "quantity")),
            [
                (StockMovement.Kind.TRANSFER, 10),
                (StockMovement.Kind.DISCARD_EXPIRED, 10),
            ],
        )

    def test_express_scan_skips_recalled_batch_and_uses_earliest_expiry(self):
        for number, days, recalled in (("Gesperrt", 10, True), ("Früh", 20, False)):
            batch = ItemBatch.objects.create(
                station=self.station,
                item=self.item_rocuronium,
                batch_number=number,
                is_recalled=recalled,
                manufacturer_exp_date=timezone.localdate() + timedelta(days=days),
            )
            StockItem.objects.create(
                station=self.station, item=batch.item, batch=batch, location=self.central_loc, quantity=5
            )
        url = reverse("warehouse_express_transfer")
        target = {"target_location_slug": self.vehicle_loc.slug}
        blocked = ItemBatch.objects.get(batch_number="Gesperrt")
        self.client.post(url, {**target, "batch_id": blocked.pk})
        self.client.post(url, {**target, "barcode": "Unbekannt"})
        self.assertFalse(StockMovement.objects.exists())
        self.client.post(url, {**target, "barcode": self.item_rocuronium.pzn})
        moved = StockMovement.objects.get()
        self.assertEqual(moved.batch.batch_number, "Früh")
        self.assertEqual(moved.batch.effective_date, moved.batch.manufacturer_exp_date)
        self.assertEqual(moved.target_location, self.vehicle_loc)
        self.assertEqual(self.item_rocuronium.total_stock, 15)

    def test_lead_can_register_rename_and_receive_an_item(self):
        data = {"name": "Verband A", "unit": "pcs", "category": "bandage", "min_stock": 3, "target_stock": 8}
        create = reverse("warehouse_item_create")
        self.assertContains(self.client.get(create), 'name="min_stock"')
        invalid = self.client.post(create, {**data, "min_stock": -1})
        self.assertIn("min_stock", invalid.context["form"].errors)
        self.assertFalse(MedicalItem.objects.filter(name=data["name"]).exists())
        response = self.client.post(create, data)
        item = MedicalItem.objects.get(station=self.station, name=data["name"])
        detail = reverse("warehouse_item_detail", args=[item.slug])
        self.assertRedirects(response, detail)
        edit = reverse("warehouse_item_edit", args=[item.slug])
        self.assertContains(self.client.get(edit), data["name"])
        self.assertRedirects(self.client.post(edit, {**data, "name": "Verband B"}), detail)
        item.refresh_from_db()
        self.assertEqual(item.name, "Verband B")

        receive = reverse("warehouse_batch_create", args=[item.slug])
        delivery = {
            "initial_location": self.central_loc.pk,
            "batch_number": "B-7",
            "manufacturer_exp_date": self.batch_1.manufacturer_exp_date.isoformat(),
        }
        self.client.post(receive, {**delivery, "initial_quantity": 0})
        self.assertFalse(item.batches.exists())
        self.assertFalse(item.movements.exists())
        self.assertRedirects(self.client.post(receive, {**delivery, "initial_quantity": 3}), detail)
        self.assertEqual(item.total_stock, 3)
        self.assertFalse(item.is_under_min_stock)
        movement = item.movements.get()
        self.assertEqual((movement.kind, movement.quantity), (StockMovement.Kind.INBOUND, 3))
        self.assertEqual(movement.batch.batch_number, "B-7")
        self.assertEqual(movement.target_location, self.central_loc)
        self.assertEqual(movement.actor, self.user)

    def test_member_cannot_create_or_edit_items(self):
        self.membership.role = Membership.Role.MEMBER
        self.membership.save()
        data = {"name": "Verband B", "unit": "pcs", "category": "bandage", "min_stock": 3, "target_stock": 8}
        self.assertRedirects(self.client.post(reverse("warehouse_item_create"), data), reverse("warehouse_dashboard"))
        item = self.item_rocuronium
        self.assertRedirects(
            self.client.post(reverse("warehouse_item_edit", args=[item.slug]), data),
            reverse("warehouse_item_detail", args=[item.slug]),
        )
        self.assertEqual(list(self.station.medical_items.values_list("name", flat=True)), [item.name])

    def test_dashboard_distinguishes_expiry_recall_and_low_stock(self):
        today = timezone.localdate()
        self.enterContext(patch("core.warehouse_models.timezone.localdate", return_value=today))
        for name, days, recalled in (
            ("Alt", -1, False),
            ("Bald", 30, False),
            ("Später", 31, False),
            ("Rückruf", 1, True),
        ):
            item = MedicalItem.objects.create(station=self.station, name=name, slug=f"artikel-{days}")
            batch = ItemBatch.objects.create(
                item=item,
                station=self.station,
                batch_number=name,
                manufacturer_exp_date=today + timedelta(days=days),
                is_recalled=recalled,
            )
            StockItem.objects.create(
                station=self.station, item=item, batch=batch, location=self.central_loc, quantity=1
            )
        url = reverse("warehouse_dashboard")
        for mode, names in (
            ("urgent", {"Alt", "Bald"}),
            ("warning", {"Später"}),
            ("recalled", {"Rückruf"}),
            ("low_stock", {"Alt", "Bald", "Später", "Rückruf"}),
        ):
            with self.subTest(mode=mode):
                ctx = self.client.get(url, {"filter": mode}).context
                self.assertEqual({item.name for item in ctx["items"]}, names)
                for level in ("overdue", "critical", "warning", "recalled", "ok"):
                    self.assertEqual(ctx[f"{level}_count"], 1)
        result = self.client.get(url, {"q": "lot-2026", "category": MedicalItem.Category.MEDICATION})
        self.assertEqual(result.context["items"], [self.item_rocuronium])

    def test_recalled_batch_can_be_discarded(self):
        self.batch_1.is_recalled = True
        self.batch_1.save()
        response = self.client.post(
            reverse("warehouse_stock_consume", args=[self.batch_1.pk]),
            {
                "location_id": self.central_loc.pk,
                "quantity": 10,
                "is_discard": "1",
                "reason": "Rückgabe nach Rückruf",
            },
        )
        self.assertRedirects(
            response,
            reverse("warehouse_item_detail", args=[self.item_rocuronium.slug]),
            fetch_redirect_response=False,
        )
        self.assertFalse(self.batch_1.stock_items.exists())
        movement = self.batch_1.movements.get()
        self.assertEqual(movement.kind, StockMovement.Kind.DISCARD_EXPIRED)
        self.assertEqual(movement.quantity, 10)

    def test_recalled_batch_cannot_be_transferred_to_any_location(self):
        other_loc = StorageLocation.objects.create(
            station=self.station,
            slug="sonstiger-ort",
            name="Sonstiger Schrank",
            kind=StorageLocation.Kind.OTHER,
        )
        self.batch_1.is_recalled = True
        self.batch_1.save()
        response = self.client.post(
            reverse("warehouse_stock_transfer", args=[self.batch_1.pk]),
            {
                "source_location": self.central_loc.pk,
                "target_location": other_loc.pk,
                "quantity": 1,
            },
        )
        self.assertRedirects(
            response,
            reverse("warehouse_item_detail", args=[self.item_rocuronium.slug]),
            fetch_redirect_response=False,
        )
        self.assertEqual(
            list(self.batch_1.stock_items.values_list("location", "quantity")),
            [(self.central_loc.pk, 10)],
        )
        self.assertFalse(self.batch_1.movements.exists())

    def test_express_transfer_rejects_missing_central_location(self):
        self.stock_1.location = self.vehicle_loc
        self.stock_1.save(update_fields=["location"])
        self.central_loc.delete()
        response = self.client.post(
            reverse("warehouse_express_transfer"),
            {
                "target_location_slug": self.vehicle_loc.slug,
                "batch_id": self.batch_1.pk,
                "quantity": "1",
            },
        )
        self.assertRedirects(response, reverse("warehouse_dashboard"), fetch_redirect_response=False)
        self.batch_1.refresh_from_db()
        self.assertIsNone(self.batch_1.out_of_fridge_date)
        self.assertEqual(self.stock_1.quantity, 10)
        self.assertFalse(self.batch_1.movements.exists())

    def test_invalid_quantities_are_rejected_in_consume_and_transfers(self):
        consume_url = reverse("warehouse_stock_consume", args=[self.batch_1.pk])
        transfer_url = reverse("warehouse_stock_transfer", args=[self.batch_1.pk])
        express_url = reverse("warehouse_express_transfer")
        detail_url = reverse("warehouse_item_detail", args=[self.item_rocuronium.slug])
        dashboard_url = reverse("warehouse_dashboard")

        for bad_qty in ("keine Zahl", "0", "-3", ""):
            with self.subTest(endpoint="consume", quantity=bad_qty):
                resp = self.client.post(consume_url, {"location_id": self.central_loc.pk, "quantity": bad_qty})
                self.assertRedirects(resp, detail_url, fetch_redirect_response=False)
                self.stock_1.refresh_from_db()
                self.assertEqual(self.stock_1.quantity, 10)
                self.assertFalse(self.batch_1.movements.exists())

            with self.subTest(endpoint="transfer", quantity=bad_qty):
                resp = self.client.post(
                    transfer_url,
                    {
                        "source_location": self.central_loc.pk,
                        "target_location": self.vehicle_loc.pk,
                        "quantity": bad_qty,
                    },
                )
                self.assertRedirects(resp, detail_url, fetch_redirect_response=False)
                self.batch_1.refresh_from_db()
                self.assertIsNone(self.batch_1.out_of_fridge_date)
                self.assertEqual(
                    list(self.batch_1.stock_items.values_list("location", "quantity")),
                    [(self.central_loc.pk, 10)],
                )
                self.assertFalse(self.batch_1.movements.exists())

            with self.subTest(endpoint="express", quantity=bad_qty):
                resp = self.client.post(
                    express_url,
                    {
                        "target_location_slug": self.vehicle_loc.slug,
                        "batch_id": self.batch_1.pk,
                        "quantity": bad_qty,
                    },
                )
                self.assertRedirects(resp, dashboard_url, fetch_redirect_response=False)
                self.batch_1.refresh_from_db()
                self.assertIsNone(self.batch_1.out_of_fridge_date)
                self.assertEqual(
                    list(self.batch_1.stock_items.values_list("location", "quantity")),
                    [(self.central_loc.pk, 10)],
                )
                self.assertFalse(self.batch_1.movements.exists())

    def _batch(self, number, days, *stocks, item=None):
        item = item or self.item_rocuronium
        batch = ItemBatch.objects.create(
            station=self.station,
            item=item,
            batch_number=number,
            manufacturer_exp_date=timezone.localdate() + timedelta(days=days),
        )
        for location, quantity in stocks:
            StockItem.objects.create(station=self.station, item=item, batch=batch, location=location, quantity=quantity)
        return batch

    def _messages(self, response):
        return [str(message) for message in response.context["messages"]]

    def test_dashboard_ignores_batches_without_stock(self):
        self._batch("LEER-ALT", -40)
        self._batch("NULL-ALT", -30, (self.central_loc, 0))
        url = reverse("warehouse_dashboard")
        context = self.client.get(url).context
        self.assertEqual((context["overdue_count"], context["ok_count"]), (0, 1))
        self.assertEqual(context["items"][0].earliest_batch, self.batch_1)
        self.assertEqual(self.client.get(url, {"filter": "urgent"}).context["items"], [])

    def _receive(self, **changes):
        return self.client.post(
            reverse("warehouse_batch_create", args=[self.item_rocuronium.slug]),
            {
                "batch_number": self.batch_1.batch_number,
                "manufacturer_exp_date": self.batch_1.manufacturer_exp_date.isoformat(),
                "initial_location": self.central_loc.pk,
                "initial_quantity": "5",
                **changes,
            },
            follow=True,
        )

    def test_second_delivery_of_the_same_batch_adds_stock(self):
        self.assertEqual(self._receive().status_code, 200)
        self._receive(initial_location=self.vehicle_loc.pk)
        self.assertEqual(self.item_rocuronium.batches.count(), 1)
        self.assertEqual(
            dict(self.batch_1.stock_items.values_list("location_id", "quantity")),
            {self.central_loc.pk: 15, self.vehicle_loc.pk: 5},
        )
        self.assertEqual(
            list(self.batch_1.movements.values_list("kind", "quantity")), [(StockMovement.Kind.INBOUND, 5)] * 2
        )
        # Auch eine leer gebuchte Charge nimmt eine Nachlieferung an.
        self.batch_1.stock_items.all().delete()
        self._receive()
        self.assertEqual(self.item_rocuronium.total_stock, 5)

    def test_second_delivery_keeps_the_earlier_cooling_interruption(self):
        today = timezone.localdate()
        for posted, expected in ((today, today), (today - timedelta(days=3),) * 2, (today, today - timedelta(days=3))):
            self._receive(out_of_fridge_date=posted.isoformat())
            self.batch_1.refresh_from_db()
            self.assertEqual(self.batch_1.out_of_fridge_date, expected)
            self.assertEqual(self.batch_1.calculated_exp_date, expected + timedelta(days=84))

    def test_second_delivery_with_other_expiry_or_recalled_batch_is_refused(self):
        other_date = self.batch_1.manufacturer_exp_date + timedelta(days=1)
        response = self._receive(manufacturer_exp_date=other_date.isoformat())
        self.assertIn(f"bereits mit MHD {self.batch_1.manufacturer_exp_date:%d.%m.%Y}", self._messages(response)[0])
        ItemBatch.objects.filter(pk=self.batch_1.pk).update(is_recalled=True)
        self.assertIn("gesperrt", self._messages(self._receive())[0])
        self.stock_1.refresh_from_db()
        self.assertEqual(self.stock_1.quantity, 10)
        self.assertFalse(StockMovement.objects.exists())

    def test_reorder_task_is_due_today_and_only_open_tasks_block_a_new_one(self):
        self.stock_1.delete()
        today = task_day(self.station)
        tasks = StationTask.objects.filter(station=self.station)
        # Alt-Aufgabe ohne Termin: erscheint nie und darf die neue nicht verhindern.
        StationTask.objects.create(
            station=self.station,
            title="Apotheken-Bestellung auslösen: 1 Artikel unter Mindestbestand",
            band=StationTask.Band.EXTRA,
            repeat=StationTask.Repeat.ONCE,
        )

        def create():
            self.client.post(reverse("warehouse_reorder_proposal"), {"create_task": "1"})
            return tasks.count()

        self.assertEqual(create(), 2)
        task = tasks.latest("pk")
        self.assertTrue(task.applies_to_date(today))
        self.assertEqual(create(), 2)
        StationTaskCompletion.objects.create(task=task, station=self.station, work_date=today, completed_by=self.user)
        self.assertEqual(create(), 3)
        tasks.update(is_active=False)
        self.assertEqual(create(), 4)

    def _express(self, **data):
        response = self.client.post(
            reverse("warehouse_express_transfer"),
            {"target_location_slug": self.vehicle_loc.slug, "quantity": "2", **data},
            follow=True,
        )
        return self._messages(response)[0]

    def test_express_transfer_finds_stock_in_the_fridge(self):
        fridge = StorageLocation.objects.create(
            station=self.station, slug="kuehl", name="Kühlschrank", kind=StorageLocation.Kind.FRIDGE
        )
        batch = self._batch("KALT", 200, (fridge, 20))
        self._express(batch_id=batch.pk)
        moved = StockMovement.objects.get()
        self.assertEqual((moved.batch, moved.source_location, moved.quantity), (batch, fridge, 2))
        self.assertEqual(batch.stock_items.get(location=fridge).quantity, 18)

    def test_express_scan_skips_empty_short_and_expired_batches(self):
        self._batch("LEER", 10)
        self._batch("KNAPP", 20, (self.central_loc, 1))
        expired = self._batch("ALT", -1, (self.central_loc, 9))
        self._express(barcode=self.item_rocuronium.pzn)
        self.assertEqual(StockMovement.objects.get().batch, self.batch_1)
        self.assertIn("abgelaufen", self._express(batch_id=expired.pk))
        self.assertIn("Verfügbar: 8", self._express(barcode=self.item_rocuronium.pzn, quantity="50"))
        self.assertEqual(StockMovement.objects.count(), 1)

    def test_express_transfer_does_not_use_the_target_as_source(self):
        self._express(batch_id=self.batch_1.pk, target_location_slug=self.central_loc.slug)
        self.assertFalse(StockMovement.objects.exists())


@skipUnless(connection.vendor == "postgresql", "Sperrverhalten nur unter PostgreSQL prüfbar")
class WarehouseLockTests(TransactionTestCase):
    """Zwei gleichzeitige Anfragen mit eigener Verbindung."""

    def setUp(self):
        self.station = Station.objects.create(name="RW Sperre", slug="rw-sperre", warehouse_enabled=True)
        self.user = User.objects.create_user(username="lager-sperre")
        Membership.objects.create(user=self.user, station=self.station, role=Membership.Role.SHIFT_LEAD)
        self.central, self.vehicle = (
            StorageLocation.objects.create(station=self.station, slug=kind, name=kind, kind=kind)
            for kind in (StorageLocation.Kind.CENTRAL, StorageLocation.Kind.VEHICLE)
        )
        self.item = MedicalItem.objects.create(station=self.station, slug="artikel", name="Artikel")
        self.exp = timezone.localdate() + timedelta(days=365)
        self.batch = ItemBatch.objects.create(
            station=self.station, item=self.item, batch_number="L1", manufacturer_exp_date=self.exp
        )
        StockItem.objects.create(
            station=self.station, item=self.item, batch=self.batch, location=self.central, quantity=10
        )

    def _parallel(self, first, second):
        """Beide Anfragen: Die erste hält beim Schreiben inne, bis die zweite wartet oder fertig ist."""
        clients = [Client(), Client()]
        for client in clients:
            client.force_login(self.user)
        writing, finished, errors = threading.Event(), threading.Event(), []
        original = StockMovement.save

        def slow_save(movement, *args, **kwargs):
            if threading.current_thread().name == "erste":
                writing.set()
                # Ohne Sperre endet die zweite Anfrage sofort, mit Sperre wartet sie auf diese hier.
                finished.wait(1)
            return original(movement, *args, **kwargs)

        def run(client, request):
            try:
                name, args, data = request
                response = client.post(reverse(name, args=args), data)
                if response.status_code != 302:
                    errors.append(response.status_code)
            except Exception as exc:  # pragma: no cover - nur bei Regression
                errors.append(repr(exc))
            finally:
                connection.close()
                if client is clients[1]:
                    finished.set()

        with patch.object(StockMovement, "save", slow_save):
            one = threading.Thread(target=run, args=(clients[0], first), name="erste")
            one.start()
            self.assertTrue(writing.wait(10))
            two = threading.Thread(target=run, args=(clients[1], second), name="zweite")
            two.start()
            for thread in (one, two):
                thread.join(20)
        self.assertEqual(errors, [])

    def _stock(self):
        return dict(self.batch.stock_items.values_list("location_id", "quantity"))

    def _requests(self):
        return {
            "consume": (
                "warehouse_stock_consume",
                [self.batch.pk],
                {"location_id": self.central.pk, "quantity": "6"},
            ),
            "transfer": (
                "warehouse_stock_transfer",
                [self.batch.pk],
                {"source_location": self.central.pk, "target_location": self.vehicle.pk, "quantity": "6"},
            ),
            "express": (
                "warehouse_express_transfer",
                [],
                {"target_location_slug": self.vehicle.slug, "barcode": "L1", "quantity": "6"},
            ),
        }

    def test_parallel_withdrawals_cannot_exceed_the_stock(self):
        requests = self._requests()
        for first, second in (("consume", "consume"), ("transfer", "express"), ("express", "transfer")):
            with self.subTest(first=first, second=second):
                StockItem.objects.all().delete()
                StockItem.objects.create(
                    station=self.station, item=self.item, batch=self.batch, location=self.central, quantity=10
                )
                before = StockMovement.objects.count()
                self._parallel(requests[first], requests[second])
                self.assertEqual(StockMovement.objects.count() - before, 1)
                self.assertEqual(self._stock()[self.central.pk], 4)

    def test_parallel_deposits_are_both_kept(self):
        name, args, data = self._requests()["transfer"]
        small = (name, args, {**data, "quantity": "2"})
        self._parallel(small, small)
        self.assertEqual(self._stock(), {self.central.pk: 6, self.vehicle.pk: 4})

    def test_recall_blocks_a_waiting_withdrawal(self):
        recall = ("warehouse_batch_recall", [], {"batch_number": "L1", "reason": "Rückruf"})
        self._parallel(recall, self._requests()["consume"])
        self.assertEqual(self._stock(), {self.central.pk: 10})
        self.assertEqual(StockMovement.objects.get().kind, StockMovement.Kind.RECALL_QUARANTINE)

    def test_parallel_receipt_of_a_new_batch(self):
        receipt = (
            "warehouse_batch_create",
            [self.item.slug],
            {
                "batch_number": "NEU",
                "manufacturer_exp_date": self.exp.isoformat(),
                "initial_location": self.central.pk,
                "initial_quantity": "5",
            },
        )
        self._parallel(receipt, receipt)
        self.assertEqual(StockItem.objects.get(batch__batch_number="NEU").quantity, 10)
