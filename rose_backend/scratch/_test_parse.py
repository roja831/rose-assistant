import asyncio, sys
sys.stdout.reconfigure(encoding='utf-8')
from core.extractor.proactive_extractor import parse_proactive_command
async def main():
    cases = [
        'call dona',
        'call dona in whatsapp',
        'call my brother on whatsapp',
        'whatsapp call amma',
        'whatsapp video call my sister',
        'send hai to dona in whatsapp after 2 minutes',
        'send mylocation to dona and send an emergency message too',
        'same as normal call number already saved',
        'send my live location to my brother on WhatsApp with an emergency message',
    ]
    for c in cases:
        r = await parse_proactive_command(c)
        a = (r or {}).get('action') or {}
        print('%-75s -> %s | contact=%r | msg=%r | delay=%s | sched=%s' % (c, (r or {}).get('intent_type'), a.get('contact'), a.get('message'), a.get('delay_seconds'), a.get('scheduled_send_at')))
asyncio.run(main())
