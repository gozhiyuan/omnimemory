-- Device tokens can reference only upload reservations issued to that device.
ALTER TABLE upload_objects
    ADD COLUMN IF NOT EXISTS device_id UUID REFERENCES devices(id) ON DELETE CASCADE;

ALTER TABLE upload_objects ADD COLUMN IF NOT EXISTS device_seq INTEGER;

ALTER TABLE upload_objects ADD CONSTRAINT upload_objects_device_seq_check
    CHECK (device_seq IS NULL OR device_seq >= 0);

ALTER TABLE upload_objects ADD CONSTRAINT upload_objects_device_binding_check
    CHECK (device_id IS NOT NULL OR device_seq IS NULL);

CREATE INDEX IF NOT EXISTS upload_objects_device_idx ON upload_objects(device_id);
