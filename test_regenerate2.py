from engine.multiformat_generator import regenerate_single_slot

current_team = [
    {'name': 'Blissey', 'species': 'Blissey', 'level': 100, 'baseStats': {'hp':255,'atk':10,'def':10,'spa':10,'spd':10,'spe':50}, 'moves': ['softboiled','thunderwave','toxic','healbell'], 'item': 'leftovers', 'ability': 'naturalcure', 'gender': 'F', 'ivs': {'hp':31,'atk':31,'def':31,'spa':31,'spd':31,'spe':31}, 'evs': {'hp':252,'atk':0,'def':0,'spa':0,'spd':0,'spe':4}},
    {'name': 'Landorus-T', 'species': 'Landorus-T', 'level': 100, 'baseStats': {'hp':180,'atk':145,'def':115,'spa':75,'spd':115,'spe':91}, 'moves': ['earthquake','u-turn','stealthrock','knockoff'], 'item': 'choiceband', 'ability': 'intimidate', 'gender': 'M', 'ivs': {'hp':31,'atk':31,'def':31,'spa':31,'spd':31,'spe':31}, 'evs': {'hp':252,'atk':252,'def':4,'spe':228}},
    {'name': 'Dragapult', 'species': 'Dragapult', 'level': 100, 'baseStats': {'hp':78,'atk':120,'def':75,'spa':150,'spd':75,'spe':142}, 'moves': ['dracometeor','u-turn','shadowball','focusblast'], 'item': 'choicescarf', 'ability': 'infiltrator', 'gender': 'M', 'ivs': {'hp':31,'atk':31,'def':31,'spa':31,'spd':31,'spe':31}, 'evs': {'hp':0,'atk':252,'def':0,'spa':252,'spd':4,'spe':4}},
    {'name': 'Rillaboom', 'species': 'Rillaboom', 'level': 100, 'baseStats': {'hp':80,'atk':125,'def':75,'spa':60,'spd':75,'spe':80}, 'moves': ['grassyglide','knockoff','drum','fakeout'], 'item': 'lifeorb', 'ability': 'grassysurge', 'gender': 'M', 'ivs': {'hp':31,'atk':31,'def':31,'spa':31,'spd':31,'spe':31}, 'evs': {'hp':0,'atk':252,'def':0,'spa':0,'spd':4,'spe':228}},
    {'name': 'Heatran', 'species': 'Heatran', 'level': 100, 'baseStats': {'hp':91,'atk':90,'def':106,'spa':130,'spd':106,'spe':71}, 'moves': ['flashcannon','earthpower','stealthrock','magmstorm'], 'item': 'rockpolish', 'ability': 'flashfire', 'gender': 'M', 'ivs': {'hp':31,'atk':31,'def':31,'spa':31,'spd':31,'spe':31}, 'evs': {'hp':0,'atk':0,'def':252,'spa':252,'spd':4,'spe':4}},
    {'name': 'Ferrothorn', 'species': 'Ferrothorn', 'level': 100, 'baseStats': {'hp':108,'atk':92,'def':140,'spa':94,'spd':140,'spe':25}, 'moves': ['spikes','ganonn','leechseed','firebrand'], 'item': 'leftovers', 'ability': 'ironbarbs', 'gender': 'M', 'ivs': {'hp':31,'atk':31,'def':31,'spa':31,'spd':31,'spe':31}, 'evs': {'hp':0,'atk':0,'def':252,'spa':0,'spd':252,'spe':4}},
]

try:
    res = regenerate_single_slot('gen9ou', current_team, 2, validate=True)
    print('regenerate_single_slot gen9ou OK:', res['ok'], 'new_species:', res['new_species'])
    print('team valid:', res['team']['legality'].get('valid'))
except ValueError as e:
    print('regenerate_single_slot gen9ou ValueError:', e)
except Exception as e:
    print('regenerate_single_slot gen9ou ERROR:', type(e).__name__, e)
    import traceback
    traceback.print_exc()