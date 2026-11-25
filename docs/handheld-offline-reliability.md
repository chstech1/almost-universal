# Handheld integration reliability

The original action lifecycle tests started from the Home Assistant 0.1.3 handheld build. The current integration includes the resulting fixes.

## Reproduce the tests

Use the [Home Assistant test environment](remote-design.md#verify-the-implementation) and run the action tests against the current source.

```sh
python -m unittest discover -s tests -p test_offline_action_lifecycle.py -v
```

The [archived action patch](../tests/fixtures/handheld-v013/handheld-action-reliability-0.1.3.OFFLINE.patch) applies to the historical 0.1.3 handheld snapshot. Before the fix, the baseline could wait on a version reply after the link dropped, report readiness until a delayed disconnect callback, or finish unloading before a pending disconnect completed.

The action tests drive a real isolated Home Assistant config entry, temporary store, and integration event and task paths through a simulated Bluetooth client. They cover late notifications, duplicates within a connection, reused timestamps after reconnect, presses queued at link loss, repeated recovery, and TV and Controls profiles across unload and reload. The test records each accepted effect at the dispatch boundary and fails if a Home Assistant service is invoked. A write already handed to an external service before a disconnect is outside that boundary. The existing history tracks 128 exact key frames per connection.
