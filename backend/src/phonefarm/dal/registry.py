"""DeviceRegistry managing active DeviceDrivers, DAL providers, and live PFVF streams."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from typing import Any

from phonefarm.dal.base import DeviceDriver, DeviceProvider, DeviceSnapshot


class DeviceRegistry:
    """Coroutine-safe registry of connected devices, DAL providers, and real-time streams."""

    def __init__(self) -> None:
        self._devices: dict[str, DeviceDriver] = {}
        self._providers: dict[str, DeviceProvider] = {}
        self._frame_subscribers: dict[str, set[asyncio.Queue[bytes]]] = defaultdict(set)
        self._event_subscribers: set[asyncio.Queue[dict[str, Any]]] = set()

    def register_provider(self, provider: DeviceProvider) -> None:
        self._providers[provider.provider_kind] = provider

    def get_provider(self, kind: str) -> DeviceProvider | None:
        return self._providers.get(kind)

    def register(self, driver: DeviceDriver) -> None:
        self._devices[driver.device_id] = driver
        self.publish_event(
            {
                "event": "device.connected",
                "device": driver.to_snapshot().model_dump(),
            }
        )

    async def unregister(self, device_id: str) -> None:
        driver = self._devices.pop(device_id, None)
        if driver is not None:
            try:
                await driver.close()
            except Exception:
                pass
            self.publish_event({"event": "device.disconnected", "device_id": device_id})

    def get(self, device_id: str) -> DeviceDriver | None:
        return self._devices.get(device_id)

    def list_devices(self) -> list[DeviceSnapshot]:
        return [d.to_snapshot() for d in self._devices.values()]

    def subscribe_frames(self, device_id: str, max_queue: int = 4) -> asyncio.Queue[bytes]:
        queue: asyncio.Queue[bytes] = asyncio.Queue(maxsize=max_queue)
        self._frame_subscribers[device_id].add(queue)
        driver = self._devices.get(device_id)
        if driver is not None and driver.latest_frame is not None:
            queue.put_nowait(driver.latest_frame)
        return queue

    def unsubscribe_frames(self, device_id: str, queue: asyncio.Queue[bytes]) -> None:
        subs = self._frame_subscribers.get(device_id)
        if subs is not None:
            subs.discard(queue)

    def publish_frame(self, device_id: str, pfvf_bytes: bytes) -> None:
        driver = self._devices.get(device_id)
        if driver is not None:
            driver.latest_frame = pfvf_bytes
            driver.touch_seen()
        for queue in list(self._frame_subscribers.get(device_id, ())):
            if queue.full():
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                queue.put_nowait(pfvf_bytes)
            except asyncio.QueueFull:
                pass

    def subscribe_events(self, max_queue: int = 64) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=max_queue)
        self._event_subscribers.add(queue)
        return queue

    def unsubscribe_events(self, queue: asyncio.Queue[dict[str, Any]]) -> None:
        self._event_subscribers.discard(queue)

    def publish_event(self, payload: dict[str, Any]) -> None:
        for queue in list(self._event_subscribers):
            if queue.full():
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                queue.put_nowait(payload)
            except asyncio.QueueFull:
                pass
