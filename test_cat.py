import sys
sys.path.insert(0, '.')
from engine.generator_catalog import build_generator_catalog

c = build_generator_catalog()
print('Catalog summary:')
print('  total:', c['totalFormats'])
print('  supported:', c['supportedCount'])
print('  unsupported:', c['unsupportedCount'])
print('  categories:')
for cat in c['categories']:
    print('    %s: %d formats, %d supported' % (cat['id'], cat['count'], cat['supportedCount']))
print()
print('Unavailable requested:')
for u in c['unavailableRequested']:
    print('  %s - %s...' % (u['label'], u['reason'][:60]))
print()
# Check format entries
supported = [f for f in c['formats'] if f.get('supported')]
unsupported = [f for f in c['formats'] if not f.get('supported')]
print('Supported formats sample:')
for f in supported[:3]:
    cats = f.get('selectorCategories', [])
    print('  %s: %s... cats=%s status=%s' % (f['id'], f['name'][:40], cats, f['status']))
print('Unsupported formats sample:')
for f in unsupported[:3]:
    print('  %s: %s... status=%s reason=%s[:50]' % (f['id'], f['name'][:40], f['status'], f.get('reason','')[:50]))