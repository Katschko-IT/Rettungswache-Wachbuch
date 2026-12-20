from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.models import Membership, Station, StationTask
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
            ItemBatch.objects.create(
                item=item,
                station=self.station,
                batch_number=name,
                manufacturer_exp_date=today + timedelta(days=days),
                is_recalled=recalled,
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
