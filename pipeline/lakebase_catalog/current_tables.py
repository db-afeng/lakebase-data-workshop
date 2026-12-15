# Current state of the DataCart tables in Lakebase, read through a Unity Catalog catalog (USE_CDF_PIPELINES = False).
#
# There is no change feed to replay here (that's the Lakehouse Sync path in pipeline/lakehouse_sync/, which also needs
# a catalog that isn't on default storage, so it can't run on Free Edition). Instead, notebook 04 registers the Lakebase
# database as a Unity Catalog catalog, and each
# pipeline update reads the live Postgres tables through it as a snapshot. AUTO CDC FROM SNAPSHOT compares that snapshot
# with the previous one and applies only the differences: new rows are inserted, changed rows updated, missing rows
# deleted. The result is the same <table>_current streaming tables as the Lakehouse Sync path, so everything downstream
# (product_insights, the synced tables, the app) is unchanged.
#
# AUTO CDC FROM SNAPSHOT is Python only, which is why this file is not SQL like the others.

from pyspark import pipelines as dp

SOURCE = f"`{spark.conf.get('source_catalog')}`.`{spark.conf.get('source_schema')}`"

# Postgres table -> primary key
TABLES = {
    "products": ["id"],
    "inventory": ["product_id"],
    "orders": ["id"],
    "order_items": ["id"],
    "reviews": ["id"],
}

for table, keys in TABLES.items():
    dp.create_streaming_table(
        name=f"{table}_current",
        comment=f"Current state of ecommerce.{table} in Lakebase, kept up to date by AUTO CDC FROM SNAPSHOT",
    )
    dp.create_auto_cdc_from_snapshot_flow(
        target=f"{table}_current",
        source=f"{SOURCE}.{table}",
        keys=keys,
        stored_as_scd_type=1,
    )
