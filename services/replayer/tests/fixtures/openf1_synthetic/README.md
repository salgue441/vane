# SYNTHETIC data in the shape of the OpenF1 API

Everything in this directory was written by hand. None of it came from OpenF1:
the session keys, times, laps, telemetry values and messages are invented. It
only imitates the field names and types of the API's responses, so tests never
download anything and no OpenF1 data is redistributed.

The session it describes is aimed at the race of the committed weekend fixture
(2024, 21 April) and uses two of its car numbers, 1 and 4, plus a car 99 that
nobody drove. The invented race lasts five laps of 100 seconds from 07:03:00 UTC,
with a safety car on laps 3 and 4.
