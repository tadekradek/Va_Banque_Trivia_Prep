import random


def randomize_painting_ids(
    painting_ids: tuple[str, ...],
    artist_by_id: dict[str, str] | None = None,
) -> tuple[str, ...]:
    if not artist_by_id:
        return tuple(random.sample(painting_ids, len(painting_ids)))

    grouped_ids: dict[str, list[str]] = {}
    for painting_id in painting_ids:
        artist = artist_by_id.get(painting_id, "").strip()
        group_key = artist.casefold() or painting_id
        grouped_ids.setdefault(group_key, []).append(painting_id)
    for group in grouped_ids.values():
        random.shuffle(group)

    ordered_ids: list[str] = []
    previous_artist: str | None = None
    while grouped_ids:
        candidate_artists = [
            artist
            for artist in grouped_ids
            if artist != previous_artist
        ] or list(grouped_ids)
        selected_artist = random.choice(candidate_artists)
        ordered_ids.append(grouped_ids[selected_artist].pop())
        previous_artist = selected_artist
        if not grouped_ids[selected_artist]:
            del grouped_ids[selected_artist]

    return tuple(ordered_ids)
