from django.conf import settings
from django.db import migrations, models

FORWARD_SQL = """
ALTER TABLE listing_status_history
    DROP CONSTRAINT listing_status_history_actor_id_df40f22b_fk_users_id;

ALTER TABLE listing_status_history
    ADD CONSTRAINT listing_status_history_actor_id_df40f22b_fk_users_id
    FOREIGN KEY (actor_id) REFERENCES users (id)
    ON DELETE SET NULL
    DEFERRABLE INITIALLY DEFERRED;

CREATE OR REPLACE FUNCTION listings_protect_status_history()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF TG_OP = 'UPDATE'
       AND pg_trigger_depth() > 1
       AND OLD.actor_id IS NOT NULL
       AND NEW.actor_id IS NULL
       AND NOT EXISTS (
           SELECT 1 FROM users WHERE id = OLD.actor_id
       )
       AND (to_jsonb(NEW) - 'actor_id') = (to_jsonb(OLD) - 'actor_id') THEN
        RETURN NEW;
    END IF;

    RAISE EXCEPTION 'Listing status history is immutable'
        USING ERRCODE = '55000';
END;
$$;
"""

REVERSE_SQL = """
CREATE OR REPLACE FUNCTION listings_protect_status_history()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'Listing status history is immutable'
        USING ERRCODE = '55000';
END;
$$;

ALTER TABLE listing_status_history
    DROP CONSTRAINT listing_status_history_actor_id_df40f22b_fk_users_id;

ALTER TABLE listing_status_history
    ADD CONSTRAINT listing_status_history_actor_id_df40f22b_fk_users_id
    FOREIGN KEY (actor_id) REFERENCES users (id)
    ON DELETE NO ACTION
    DEFERRABLE INITIALLY DEFERRED;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("listings", "0007_listingstatushistory_database_immutability"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[
                migrations.RunSQL(
                    sql=FORWARD_SQL,
                    reverse_sql=REVERSE_SQL,
                ),
            ],
            state_operations=[
                migrations.AlterField(
                    model_name="listingstatushistory",
                    name="actor",
                    field=models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=models.DO_NOTHING,
                        related_name="listing_status_actions",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
        ),
    ]
