"""Small word lists used when comparing titles and names. All are in folded form: lower case, no accents."""

STOPWORDS = frozenset(
    # English
    "a an the of in on and or for to with by from at as its their is are be into via vs "
    # German
    "der die das den dem des ein eine einer eines und im am zur zum von vom mit auf fur bei zu aus uber "
    # French
    "le la les l un une du de d et en au aux dans sur par pour "
    # Spanish and Portuguese
    "el los las y e o del al con por para su sus una os do da dos das no na nos nas em um uma ao aos "
    # Italian and Dutch
    "il lo gli i di dei della delle nel nella het een van voor met op te".split()
)

# Enough of each language's small words to tell a translated title from a wrong one.
LANGUAGE_WORDS = {
    "en": frozenset("the of and in on for with by from an at as is are".split()),
    "de": frozenset("der die das und von im zur zum den des ein eine mit fur bei uber".split()),
    "fr": frozenset("le les des du et une dans sur aux pour par au".split()),
    "es": frozenset("el los las del y una con por para sobre".split()),
    "pt": frozenset("os do da dos das em uma na no ao para sobre".split()),
    "it": frozenset("il della delle degli dei nel nella gli di".split()),
    "nl": frozenset("het een van voor met op de en".split()),
    "pl": frozenset("w z na do od dla oraz sie po przez jako ich".split()),
    "sv": frozenset("och av for pa med ett till hos om".split()),
    "da": frozenset("og af av pa med et til hos om".split()),
    "tr": frozenset("ve bir ile icin olarak uzerine".split()),
    "id": frozenset("dan di yang pada dengan untuk dalam terhadap".split()),
    "hr": frozenset("u na za od je su kod te".split()),
}

SAME_WORD = {
    "versus": "vs", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7",
    "eight": "8", "nine": "9", "ten": "10", "ii": "2", "iii": "3", "iv": "4", "vi": "6", "vii": "7", "viii": "8",
    "ix": "9", "xi": "11", "xii": "12", "gray": "grey",
}  # fmt: skip

# One letter or two apart, but never a typo for each other.
OPPOSITES = (("hyper", "hypo"), ("intra", "inter"), ("macro", "micro"))

# Small words inside family names, such as "van der Berg".
PARTICLES = frozenset("van von der den de del della di da dos du la le ten ter el al bin ibn zu zur vom".split())

# Common East Asian family names, for records that store "Kim Dae-wook" as if Kim were the first name.
EAST_ASIAN_FAMILY_NAMES = frozenset(
    "li lee wang zhang chang liu lin chen chan yang huang wong zhao wu wou zhou chow chou xu hsu sun ma zhu "
    "chu hu guo kuo he ho gao kao luo lo zheng cheng liang xie hsieh tang song sung deng han feng cao tsao "
    "peng zeng tseng xiao tian dong pan yuan cai tsai jiang chiang yu ye yeh du su wei lu ding ren shen yao "
    "fan fang shi tan liao zou xiong jin hao bai cui kang mao qiu qin gu hou shao meng long wan duan qian "
    "yin yan niu guan geng kim park pak choi choe jung chung jeong cho jo yoon yun jang lim im oh seo suh "
    "shin kwon hwang ahn an ryu yoo hong jeon ko moon bae baek heo nam noh ha kwak nguyen tran le pham hoang "
    "phan vu vo dang bui do ngo".split()
)

# Capitalised words that turn up in a list of authors without being anyone's name.
NOT_A_NAME = frozenset(
    "et al and eds ed editor editors hrsg hg org orgs coord coords dir jr sr phd md dr prof mr mrs ms sir in the "
    "with on behalf by author authors trans translated translator proc preprint "
    "january february march april may june july august september october november december "
    "jan feb mar apr jun jul aug sep sept oct nov dec spring summer autumn fall winter".split()
)

ARXIV_SUBJECT = (
    r"(?:astro-ph|cond-mat|gr-qc|hep-(?:ex|lat|ph|th)|math(?:-ph)?|nlin|nucl-(?:ex|th)|physics|quant-ph|cs|q-bio|q-fin|"
    r"stat|eess|econ)"
)
ARXIV_NUMBER = rf"{ARXIV_SUBJECT}(?:\.[a-z]{{2}})?/\d{{7}}"  # until 2007; since then it's digits alone
