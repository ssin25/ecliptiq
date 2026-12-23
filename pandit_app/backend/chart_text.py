"""Traditional meanings, in plain words. Every line is tied to a calculated placement by insights.py."""

RISING = {
    "Aries": "You move first and think on your feet. People meet your directness before they meet your kindness.",
    "Taurus": "You come across as steady and hard to rush. People relax around you, and they notice when you dig in.",
    "Gemini": "You come across as quick, curious and easy to talk to. You often hold two opinions until one earns its place.",
    "Cancer": "You read the room before you speak. People meet your warmth early and your opinions later.",
    "Leo": "You carry yourself as if something is in your care. People look to you even when you didn't ask them to.",
    "Virgo": "You notice what is slightly off before anyone else does. People trust your eye, and sometimes feel it on them.",
    "Libra": "You make things easier between people. Others see your tact first and your firmness only when it's needed.",
    "Scorpio": "You give little away at first. People sense that you have noticed more than you have said.",
    "Sagittarius": "You come across as frank and hopeful. You would rather give the honest answer than the careful one.",
    "Capricorn": "You come across as composed and older than your years. People hand you responsibility quickly.",
    "Aquarius": "You come across as friendly but a step apart. You think about the group, and you dislike being managed.",
    "Pisces": "You come across as gentle and a little hard to pin down. You take on the mood of a place without meaning to.",
}
MOON = {
    "Aries": "You feel things fast and recover fast. Waiting is harder for you than losing.",
    "Taurus": "You settle through comfort, routine and good food. Sudden change costs you more than it shows.",
    "Gemini": "You calm down by talking it through. A worry you can name is already half its size.",
    "Cancer": "You remember how things felt long after the facts fade. Home and close people set your mood.",
    "Leo": "You need to feel appreciated by the people you give to. Warmth brings out your best quickly.",
    "Virgo": "You settle by putting things in order. When you're anxious, you start fixing.",
    "Libra": "Tension around you becomes tension in you. You think best after talking to someone fair.",
    "Scorpio": "You feel deeply and tell few people. Trust takes time, and you remember when it breaks.",
    "Sagittarius": "You need something to look forward to. A plan, a trip or a big idea lifts you quickly.",
    "Capricorn": "You keep feelings to yourself and carry on. Being useful steadies you, and asking for help comes late.",
    "Aquarius": "You step back to understand what you feel. Space helps you more than advice.",
    "Pisces": "You absorb what others feel. Quiet time is how you find your own mood again.",
}
STAR = {
    "Ashwini": "You would rather begin and correct than wait.",
    "Bharani": "You can carry a lot, and you take what you owe people seriously.",
    "Krittika": "You cut to the point and hold yourself to the same standard.",
    "Rohini": "You grow things patiently: people, places, savings, skills.",
    "Mrigashira": "A new question interests you more than a settled answer.",
    "Ardra": "You learn through upheaval and think clearly after a storm.",
    "Punarvasu": "You come back. Setbacks tend to end in a second, better attempt.",
    "Pushya": "You look after people in practical ways and like to be relied on.",
    "Ashlesha": "You see motives quickly and keep your own counsel.",
    "Magha": "Family, lineage and doing things properly matter to you.",
    "P.Phalguni": "You know how to enjoy life and put others at ease.",
    "U.Phalguni": "You keep promises, so you choose commitments carefully.",
    "Hasta": "You are good with your hands, with detail and with timing.",
    "Chitra": "You have an eye for how things look and fit together.",
    "Swati": "You need room to move, and you bend without breaking.",
    "Vishakha": "Once you pick a goal you keep at it, sometimes past the point of comfort.",
    "Anuradha": "You build loyal friendships and work well through other people.",
    "Jyeshtha": "You take charge when it matters and feel the weight of it.",
    "Mula": "You go to the root of things, even when that means starting over.",
    "P.Ashadha": "You are persuasive, and you recover your confidence quickly.",
    "U.Ashadha": "You win slowly and keep what you win.",
    "Shravana": "You listen well, and people tell you more than they planned to.",
    "Dhanishta": "You have rhythm and drive, and do well in a team with a purpose.",
    "Shatabhisha": "You work things out alone and see solutions others miss.",
    "P.Bhadrapada": "You have strong convictions and two very different gears.",
    "U.Bhadrapada": "You are patient and deep, and hard to rattle.",
    "Revati": "You look after people in transition and like to see everyone arrive safely.",
}
LESSON = {
    "Sun": "to lead without needing the credit", "Moon": "to care for others without losing yourself",
    "Mars": "to use force only where it helps", "Mercury": "to say clearly what you know",
    "Jupiter": "to trust your judgement and share it", "Venus": "to choose what you value over what merely pleases",
    "Saturn": "to be patient with slow, honest work",
}
STRONG = {
    "Sun": "You have a clear sense of direction and are comfortable being responsible.",
    "Moon": "You read people and moods well.",
    "Mars": "You act, and you finish what you start.",
    "Mercury": "You learn, explain and negotiate well.",
    "Jupiter": "You give good counsel and think long-term.",
    "Venus": "You have taste, and you make people feel welcome.",
    "Saturn": "You have stamina, and you keep your word.",
}
QUIET = {
    "Sun": "Confidence comes after proof, so give yourself evidence.",
    "Moon": "Your mood follows your sleep and surroundings, so protect both.",
    "Mars": "Energy comes in bursts, so plan in short stretches.",
    "Mercury": "Ideas arrive faster than words. Writing them down first helps.",
    "Jupiter": "You may undersell what you know. Teaching someone shows you how much it is.",
    "Venus": "Rest and pleasure tend to come last. Put them in the plan.",
    "Saturn": "Routine is hard to hold alone. Let a person or a fixed time hold you to it.",
}
RULED_BY = {
    "work": {
        "Sun": "You do best with your name on the work.", "Moon": "You work best where people and care are involved.",
        "Mars": "You like work you can attack, with a clear finish line.",
        "Mercury": "You need variety at work, and you do well explaining things.",
        "Jupiter": "You do best advising, teaching or setting direction.",
        "Venus": "You do best where taste and relationships count.",
        "Saturn": "Your standing at work is built slowly and tends to last."},
    "money": {
        "Sun": "You like to earn on your own authority, and you spend to keep your standing.",
        "Moon": "Money rises and falls with your circumstances, so a buffer steadies your mood too.",
        "Mars": "You earn by pushing and spend quickly. A pause before buying pays off.",
        "Mercury": "Money comes through skill, trade and talking. Several small streams suit you.",
        "Jupiter": "You are generous with money, and it tends to return through your good name.",
        "Venus": "You spend on comfort and beauty, and you know what is worth it.",
        "Saturn": "Savings build slowly and hold. You would rather be safe than quick."},
    "love": {
        "Sun": "You are drawn to people with presence, and you need respect both ways.",
        "Moon": "You look for tenderness, and you notice small changes in a partner's mood.",
        "Mars": "You are drawn to directness and heat. Argue about one thing at a time.",
        "Mercury": "You need someone to talk to. Silence worries you more than disagreement.",
        "Jupiter": "You want a partner to grow with, and shared values matter most.",
        "Venus": "You want affection and ease, and you give them freely.",
        "Saturn": "You take commitment seriously. Love grows through reliability more than declarations."},
    "home": {
        "Sun": "You like to set the tone at home.", "Moon": "Home is where you recover, and its mood becomes yours.",
        "Mars": "Home is active, and you would rather fix things than sit still.",
        "Mercury": "Home is full of talk, books and comings and goings.",
        "Jupiter": "You like an open, generous home with room for guests.",
        "Venus": "You make home comfortable and good to look at.",
        "Saturn": "You want home to be orderly and lasting, and you take its duties seriously."},
    "creativity": {
        "Sun": "You create to be seen, and you are proud of what you make.",
        "Moon": "Ideas come with feeling, and you are tender with children.",
        "Mars": "You create in bursts and play with energy.", "Mercury": "You play with words and ideas, and you teach easily.",
        "Jupiter": "You teach well, and children bring out your patience.",
        "Venus": "You have a natural feel for art, style and play.",
        "Saturn": "Your creative work takes discipline, and it improves with age."},
    "growth": {
        "Sun": "You want to find your own answers about what you believe.",
        "Moon": "Belief is a feeling for you before it is an argument.",
        "Mars": "You learn by doing, and you defend what you believe.", "Mercury": "You learn by reading, asking and comparing.",
        "Jupiter": "You look for teachers, and in time you become one.",
        "Venus": "You find meaning through beauty, people and travel.",
        "Saturn": "You trust what has been tested, and your wisdom comes from experience."},
}
THROUGH = {
    1: "your own initiative", 2: "savings, speech and family", 3: "writing, skills, siblings and short trips",
    4: "home, property and a settled base", 5: "creative work, teaching and children",
    6: "daily effort, service and solving problems", 7: "partnership and one-to-one work",
    8: "research, change and shared resources", 9: "teachers, study, travel and belief",
    10: "career and public responsibility", 11: "friends, networks and larger groups",
    12: "work behind the scenes, distant places and rest",
}
GUEST = {
    "Sun": "asks to be seen", "Moon": "moves with your mood", "Mars": "brings drive and some friction",
    "Mercury": "brings conversation and options", "Jupiter": "brings support and growth",
    "Venus": "brings ease and affection", "Saturn": "asks for patience, and what it builds lasts",
    "Rahu": "brings ambition and restlessness", "Ketu": "brings detachment and depth",
}
CHAPTER = {
    "Sun": "identity, authority and being seen", "Moon": "home, feelings and caring for people",
    "Mars": "effort, courage and property", "Rahu": "ambition, unfamiliar ground and fast change",
    "Jupiter": "growth, teachers, children and good judgement", "Saturn": "responsibility, structure and slow results",
    "Mercury": "learning, trade and communication", "Ketu": "letting go, focus and inner work",
    "Venus": "relationships, comfort, art and money",
}
AREAS = (("work", "Work", 10), ("money", "Money", 2), ("love", "Love", 7),
         ("home", "Home", 4), ("creativity", "Creativity and children", 5), ("growth", "Growth and belief", 9))

TITHIS = ("Pratipada", "Dwitiya", "Tritiya", "Chaturthi", "Panchami", "Shashthi", "Saptami", "Ashtami",
          "Navami", "Dashami", "Ekadashi", "Dwadashi", "Trayodashi", "Chaturdashi")
YOGAS = ("Vishkambha", "Priti", "Ayushman", "Saubhagya", "Shobhana", "Atiganda", "Sukarma", "Dhriti", "Shula",
         "Ganda", "Vriddhi", "Dhruva", "Vyaghata", "Harshana", "Vajra", "Siddhi", "Vyatipata", "Variyana",
         "Parigha", "Shiva", "Siddha", "Sadhya", "Shubha", "Shukla", "Brahma", "Indra", "Vaidhriti")
KARANAS = ("Bava", "Balava", "Kaulava", "Taitila", "Garaja", "Vanija", "Vishti")
