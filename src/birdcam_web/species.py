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
    "house_sparrow": {
        "key": "house_sparrow",
        "name_ru": "Домовый воробей",
        "name_en": "House Sparrow",
        "diet_ru": "Зерновые смеси, просо, дробленые семечки",
        "diet_en": "Grain mixes, millet, cracked sunflower seeds",
        "fact_ru": "Живёт бок о бок с человеком уже более 10 тысяч лет.",
        "fact_en": "Has lived alongside humans for over 10,000 years.",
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
    "eurasian_jay": {
        "key": "eurasian_jay",
        "name_ru": "Сойка",
        "name_en": "Eurasian Jay",
        "diet_ru": "Жёлуди, арахис, крупные семечки, кукуруза",
        "diet_en": "Acorns, peanuts, large sunflower seeds, corn",
        "fact_ru": "Мастерски подражает голосам других птиц и даже бытовым звукам.",
        "fact_en": "Master mimic capable of imitating other birds and sounds.",
    },
    "great_spotted_woodpecker": {
        "key": "great_spotted_woodpecker",
        "name_ru": "Большой пёстрый дятел",
        "name_en": "Great Spotted Woodpecker",
        "diet_ru": "Несолёное сало, орехи, семена шишек и подсолнечника",
        "diet_en": "Unsalted suet, nuts, pine cone and sunflower seeds",
        "fact_ru": "Его череп имеет специальную амортизацию для защиты мозга при стуке.",
        "fact_en": "Its skull has shock-absorbing tissue to protect the brain while drumming.",
    },
    "hawfinch": {
        "key": "hawfinch",
        "name_ru": "Обыкновенный дубонос",
        "name_en": "Hawfinch",
        "diet_ru": "Косточки вишни и сливы, семечки подсолнечника, граб",
        "diet_en": "Cherry stones, sunflower seeds, hornbeam seeds",
        "fact_ru": "Сжатие его клюва развивает усилие свыше 50 килограммов — раскалывает косточки вишни.",
        "fact_en": "Its bite force exceeds 50 kg, easily cracking cherry pits.",
    },
    "redpoll": {
        "key": "redpoll",
        "name_ru": "Обыкновенная чечётка",
        "name_en": "Common Redpoll",
        "diet_ru": "Семена берёзы и ольхи, мелкие семечки, рапс",
        "diet_en": "Birch and alder seeds, nyjer, small sunflower seeds",
        "fact_ru": "Способна переносить морозы ниже −45°C благодаря густому оперению.",
        "fact_en": "Survives temperatures below -45°C thanks to dense plumage.",
    },
    "blackbird": {
        "key": "blackbird",
        "name_ru": "Чёрный дрозд",
        "name_en": "Common Blackbird",
        "diet_ru": "Яблоки, ягоды рябины, изюм, овсяные хлопья",
        "diet_en": "Apples, rowan berries, raisins, oat flakes",
        "fact_ru": "Самцы угольно-чёрные с ярко-жёлтым клювом, а самки тёмно-бурые.",
        "fact_en": "Males are jet-black with bright orange-yellow bills; females are brown.",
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
