from __future__ import annotations

from typing import TypedDict


class SpeciesInfo(TypedDict):
    key: str
    name_ru: str
    name_en: str
    diet_ru: str
    diet_en: str
    fact_ru: str
    fact_en: str


SPECIES_CATALOG: dict[str, SpeciesInfo] = {
    "great_tit": {
        "key": "great_tit",
        "name_ru": "Большая синица",
        "name_en": "Great Tit",
        "diet_ru": "Семечки подсолнечника, несолёное сало, орехи",
        "diet_en": "Sunflower seeds, unsalted suet, nuts",
        "fact_ru": "Умеет издавать более 40 различных звуковых сигналов.",
        "fact_en": "Can produce over 40 distinct vocalizations and calls.",
    },
    "blue_tit": {
        "key": "blue_tit",
        "name_ru": "Обыкновенная лазоревка",
        "name_en": "Eurasian Blue Tit",
        "diet_ru": "Арахис, семечки, сало, мелкие семена",
        "diet_en": "Peanuts, sunflower seeds, suet, small seeds",
        "fact_ru": "Акробат кормушки: легко висит вниз головой на тонких ветках.",
        "fact_en": "Feeder acrobat capable of hanging upside down on thin twigs.",
    },
    "bullfinch": {
        "key": "bullfinch",
        "name_ru": "Обыкновенный снегирь",
        "name_en": "Eurasian Bullfinch",
        "diet_ru": "Ягоды рябины, семена ясеня, клёна и подсолнечника",
        "diet_en": "Rowan berries, ash and maple seeds, sunflower seeds",
        "fact_ru": "Ярко-красная грудка бывает только у самцов, у самок она серо-розовая.",
        "fact_en": "Only males have bright red breasts; females are pinkish-grey.",
    },
    "tree_sparrow": {
        "key": "tree_sparrow",
        "name_ru": "Полевой воробей",
        "name_en": "Eurasian Tree Sparrow",
        "diet_ru": "Просо, пшеница, овёс, мелкие семечки",
        "diet_en": "Millet, wheat, oats, small sunflower seeds",
        "fact_ru": "Отличается коричневой шапочкой и чёрными пятнышками на белых щеках.",
        "fact_en": "Recognizable by its chestnut crown and black cheek spots.",
    },
    "nuthatch": {
        "key": "nuthatch",
        "name_ru": "Обыкновенный поползень",
        "name_en": "Eurasian Nuthatch",
        "diet_ru": "Семечки, лесные орехи, жёлуди",
        "diet_en": "Sunflower seeds, hazelnuts, acorns",
        "fact_ru": "Единственная птица, умеющая бегать по стволу дерева вниз головой.",
        "fact_en": "The only bird that walks head-first down tree trunks.",
    },
    "greenfinch": {
        "key": "greenfinch",
        "name_ru": "Обыкновенная зеленушка",
        "name_en": "European Greenfinch",
        "diet_ru": "Семечки подсолнечника, конопляное семя, ягоды шиповника",
        "diet_en": "Sunflower seeds, hemp seeds, rosehips",
        "fact_ru": "Легко расщёлкивает даже самые твёрдые семечки массивным клювом.",
        "fact_en": "Cracks tough husks effortlessly with its strong conical bill.",
    },
}


def get_species_info(species_key: str) -> SpeciesInfo:
    if species_key in SPECIES_CATALOG:
        return SPECIES_CATALOG[species_key]

    clean_name = species_key.replace("_", " ").strip().title() or "Unknown Bird"
    return {
        "key": species_key,
        "name_ru": clean_name,
        "name_en": clean_name,
        "diet_ru": "Семена и зерновые смеси",
        "diet_en": "Seeds and grain mixes",
        "fact_ru": "Редкий гость на вашей кормушке.",
        "fact_en": "A special visitor at your bird feeder.",
    }
