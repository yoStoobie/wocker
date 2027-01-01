# Controller interruption checks

A global FIFO can strand an idle worker behind a job that requires a held worker. Test two capability sets and interrupt the first one. Require the other to return an actual payload result while the earlier request remains queued.

A lost response after broker cleanup is different from an unconfirmed launch. Force an exit between release and the queue update, then verify the result, execution count and cleanup after restart. Separately inject a timeout while a lease is still live and verify the worker stays unavailable until the broker confirms release.

Use a saturated broker to distinguish repeated polling from queue movement. Confirm that the heartbeat advances during a wait, queue movement extends the wait, a sustained stall ends it and the next job produces a verified receipt.
