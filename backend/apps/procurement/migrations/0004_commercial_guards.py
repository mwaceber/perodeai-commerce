from django.db import migrations

SQL = r"""
-- Guard all inbound movement paths, including positive adjustments.
CREATE FUNCTION commerce_inventory.guard_inbound_stock()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp
AS $function$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM commerce_inventory.inventory_lots l
        JOIN commerce_inventory.inventory_items i
          ON i.organization_id = l.organization_id AND i.id = l.item_id
        JOIN commerce_catalog.product_variants v
          ON v.organization_id = i.organization_id AND v.id = i.variant_id
        JOIN commerce_catalog.products p
          ON p.organization_id = v.organization_id AND p.id = v.product_id
        WHERE l.organization_id = NEW.organization_id AND l.id = NEW.lot_id
          AND v.status <> 'archived' AND p.status <> 'archived'
    ) THEN
        RAISE EXCEPTION 'Catalogue item unavailable' USING ERRCODE = '22023';
    END IF;
    RETURN NEW;
END;
$function$;

CREATE TRIGGER inventory_guard_inbound_stock
BEFORE INSERT ON commerce_inventory.stock_movements
FOR EACH ROW WHEN (NEW.quantity_delta > 0)
EXECUTE FUNCTION commerce_inventory.guard_inbound_stock();

-- Match inventory.validate_quantity before committing to an unreceivable order.
CREATE FUNCTION commerce_procurement.guard_order_quantity()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp
AS $function$
BEGIN
    IF EXISTS (
        SELECT 1 FROM commerce_catalog.product_variants
        WHERE organization_id = NEW.organization_id AND id = NEW.variant_id
          AND unit_code IN ('EA', 'DOZ')
    ) THEN
        RAISE EXCEPTION 'Count-based stock requires whole quantities'
            USING ERRCODE = '22023';
    END IF;
    RETURN NEW;
END;
$function$;

CREATE TRIGGER procurement_guard_order_quantity
BEFORE INSERT ON commerce_procurement.purchase_order_lines
FOR EACH ROW WHEN (NEW.quantity <> trunc(NEW.quantity))
EXECUTE FUNCTION commerce_procurement.guard_order_quantity();

-- Stop new commitments, while permitting cancellation and existing settlements.
CREATE FUNCTION commerce_procurement.guard_active_supplier()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp
AS $function$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM commerce_catalog.suppliers
        WHERE organization_id = NEW.organization_id AND id = NEW.supplier_id
          AND is_active
    ) THEN
        RAISE EXCEPTION 'Supplier unavailable' USING ERRCODE = '23505';
    END IF;
    RETURN NEW;
END;
$function$;

CREATE TRIGGER procurement_guard_quote_supplier
BEFORE INSERT ON commerce_procurement.supplier_quotes
FOR EACH ROW EXECUTE FUNCTION commerce_procurement.guard_active_supplier();

CREATE TRIGGER procurement_guard_order_supplier
BEFORE INSERT OR UPDATE OF status ON commerce_procurement.purchase_orders
FOR EACH ROW WHEN (NEW.status IN ('draft', 'approved', 'ordered'))
EXECUTE FUNCTION commerce_procurement.guard_active_supplier();

REVOKE ALL ON FUNCTION
    commerce_inventory.guard_inbound_stock(),
    commerce_procurement.guard_order_quantity(),
    commerce_procurement.guard_active_supplier()
FROM PUBLIC, perodeai_app, perodeai_worker, perodeai_tenant_operator;
"""


class Migration(migrations.Migration):
    dependencies = [("procurement", "0003_procurement_reporting")]
    operations = [migrations.RunSQL(sql=SQL)]
