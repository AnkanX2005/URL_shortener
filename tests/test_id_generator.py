import threading

import fakeredis

from app.id_generator import IdAllocator


def test_sequential_and_offset():
    a = IdAllocator(fakeredis.FakeRedis(decode_responses=True), block_size=5, offset=1000)
    assert [a.next_id() for _ in range(7)] == [1000 + i for i in range(7)]


def test_two_instances_never_collide():
    shared = fakeredis.FakeRedis(decode_responses=True)
    a, b = IdAllocator(shared, 10), IdAllocator(shared, 10)
    ids = []

    def work(alloc):
        ids.extend(alloc.next_id() for _ in range(200))

    threads = [threading.Thread(target=work, args=(x,)) for x in (a, b, a, b)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(ids) == 800 and len(set(ids)) == 800


def test_counter_floor():
    r = fakeredis.FakeRedis(decode_responses=True)
    a = IdAllocator(r, 10)
    a.ensure_counter_at_least(500)
    assert a.next_id() == 500
