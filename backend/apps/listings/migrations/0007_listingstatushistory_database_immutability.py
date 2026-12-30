from django.db import migrations

FORWARD_SQL = """
CREATE FUNCTION listings_protect_status_history()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'Listing status history is immutable'
        USING ERRCODE = '55000';
END;
$$;

CREATE TRIGGER listings_status_history_immutable
BEFORE UPDATE OR DELETE ON listing_status_history
FOR EACH ROW
EXECUTE FUNCTION listings_protect_status_history();
"""

REVERSE_SQL = """
DROP TRIGGER listings_status_history_immutable ON listing_status_history;
DROP FUNCTION listings_protect_status_history();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("listings", "0006_remove_listingstatushistory_listing_status_hist_created_valid_and_more"),
    ]

    operations = [
        migrations.RunSQL(
            sql=FORWARD_SQL,
            reverse_sql=REVERSE_SQL,
        ),
    ]
