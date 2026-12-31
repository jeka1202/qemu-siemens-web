#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Implement independently documented C55 polled keyboard matrix.

Siemens A55/C55 repair V1.20 p48, read alongside IFX V1.10 p45:
KB0..5 are output scan rows, KB6..9 input columns. KB7 also has
an unconditional ON/OFF contact to ground. The old power-only
behavior remains default; no automatic key presses.
"""
from pathlib import Path
import sys
p=Path(sys.argv[1])/"hw/ifx16/keypad/pmb7850_keypad.c"
s=p.read_text()
def once(a,b):
    global s
    assert s.count(a)==1,(a,s.count(a))
    s=s.replace(a,b,1)
once("    bool power_key;", "    bool power_key;\n    bool c55_matrix;\n    uint32_t c55_keys;")
anchor="static uint32_t keypad_read(Ifx16Module *module,uint32_t offset) {"
once(anchor,r'''
/* The physical C55 contact rows and columns from the service diagram. */
typedef struct { unsigned row,col; } C55Contact;
static const C55Contact c55_contacts[]={
    {4,0},{3,0},{2,0},{5,0}, /* left, up, down, right */
    {0,3},                     /* send */
    {5,2},{4,3},{4,2},{4,1}, /* 0,1,2,3 */
    {3,3},{3,2},{3,1},         /* 4,5,6 */
    {2,3},{2,2},{2,1},         /* 7,8,9 */
    {5,3},{5,1},              /* star, hash */
};
static uint32_t c55_matrix_input(Pmb7850Keypad *s)
{
    uint32_t value=s->power_key?0x000d:0x000f;
    if (!s->c55_matrix)
        return value;
    for (unsigned i=0;i<ARRAY_SIZE(c55_contacts);i++){
        const C55Contact *contact=&c55_contacts[i];
        if ((s->c55_keys&(1u<<i)) && !(s->output&(1u<<contact->row)))
            value&=~(1u<<contact->col);
    }
    return value;
}
'''+anchor)
once("        return s->power_key?0x000d:0x000f;","        return c55_matrix_input(s);")
anchor="static void keypad_init(Object *obj) {"
once(anchor,r'''
static bool get_c55_matrix(Object *obj,Error **errp)
{
    return PMB7850_KEYPAD(obj)->c55_matrix;
}
static void set_c55_matrix(Object *obj,bool value,Error **errp)
{
    Pmb7850Keypad *s=PMB7850_KEYPAD(obj);
    s->c55_matrix=value;
    if(!value)s->c55_keys=0;
}
#define C55_KEY_CALLBACK(name,index) \
static bool get_c55_##name(Object *obj,Error **errp) { \
    return !!(PMB7850_KEYPAD(obj)->c55_keys&(1u<<(index))); \
} \
static void set_c55_##name(Object *obj,bool v,Error **errp) { \
    Pmb7850Keypad *s=PMB7850_KEYPAD(obj); \
    if(v)s->c55_keys|=1u<<(index);else s->c55_keys&=~(1u<<(index)); \
}
C55_KEY_CALLBACK(left,0)
C55_KEY_CALLBACK(up,1)
C55_KEY_CALLBACK(down,2)
C55_KEY_CALLBACK(right,3)
C55_KEY_CALLBACK(send,4)
C55_KEY_CALLBACK(k0,5)
C55_KEY_CALLBACK(k1,6)
C55_KEY_CALLBACK(k2,7)
C55_KEY_CALLBACK(k3,8)
C55_KEY_CALLBACK(k4,9)
C55_KEY_CALLBACK(k5,10)
C55_KEY_CALLBACK(k6,11)
C55_KEY_CALLBACK(k7,12)
C55_KEY_CALLBACK(k8,13)
C55_KEY_CALLBACK(k9,14)
C55_KEY_CALLBACK(star,15)
C55_KEY_CALLBACK(hash,16)
#undef C55_KEY_CALLBACK
'''+anchor)
once('    object_property_add_bool(obj,"power-key",get_power_key,set_power_key);',r'''
    object_property_add_bool(obj,"power-key",get_power_key,set_power_key);
    object_property_add_bool(obj,"c55-matrix",get_c55_matrix,set_c55_matrix);
#define C55_KEY_PROPERTY(label,name) object_property_add_bool(obj,"c55-key-" label,get_c55_##name,set_c55_##name)
    C55_KEY_PROPERTY("left",left);
    C55_KEY_PROPERTY("up",up);
    C55_KEY_PROPERTY("down",down);
    C55_KEY_PROPERTY("right",right);
    C55_KEY_PROPERTY("send",send);
    C55_KEY_PROPERTY("0",k0);
    C55_KEY_PROPERTY("1",k1);
    C55_KEY_PROPERTY("2",k2);
    C55_KEY_PROPERTY("3",k3);
    C55_KEY_PROPERTY("4",k4);
    C55_KEY_PROPERTY("5",k5);
    C55_KEY_PROPERTY("6",k6);
    C55_KEY_PROPERTY("7",k7);
    C55_KEY_PROPERTY("8",k8);
    C55_KEY_PROPERTY("9",k9);
    C55_KEY_PROPERTY("star",star);
    C55_KEY_PROPERTY("hash",hash);
#undef C55_KEY_PROPERTY
''')
p.write_text(s)
