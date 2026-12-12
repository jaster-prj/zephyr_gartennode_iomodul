/*
 * Logical relay contact behavior for the GartenNode I/O module QEMU model.
 * This models contact outcomes only; it does not model mains voltage.
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#include "qemu/osdep.h"
#include "qapi/error.h"
#include "qapi/visitor.h"
#include "qobject/qdict.h"
#include "qobject/qjson.h"
#include "qobject/qnum.h"
#include "qobject/qstring.h"
#include "qobject/qobject.h"
#include "qom/object.h"
#include "qom/object_interfaces.h"
#include "relay_model.h"

#define TYPE_GARTENNODE_IOMODUL_RELAY_BANK "gartennode-iomodul-relay-bank"
OBJECT_DECLARE_SIMPLE_TYPE(IOModulRelayBank, GARTENNODE_IOMODUL_RELAY_BANK)

#define RELAY_COUNT 8

struct IOModulRelayBank {
    Object parent_obj;
    GartenNodeRelayModel model;
    char *error_configuration;
};

static void relay_qobject_unref(QObject *obj)
{
    qobject_unref(obj);
}

G_DEFINE_AUTOPTR_CLEANUP_FUNC(QObject, relay_qobject_unref)

static void relay_set_configuration(Object *obj, Visitor *v, const char *name,
                                    void *opaque, Error **errp)
{
    IOModulRelayBank *s = GARTENNODE_IOMODUL_RELAY_BANK(obj);
    g_autofree char *json = NULL;
    g_autoptr(QObject) parsed = NULL;
    GartenNodeRelayModel candidate;
    QDict *config;
    const char *key;
    QObject *value;

    if (!visit_type_str(v, name, &json, errp)) {
        return;
    }
    parsed = qobject_from_json(json, errp);
    if (!parsed) {
        return;
    }
    if (qobject_type(parsed) != QTYPE_QDICT) {
        error_setg(errp, "error-configuration must be a JSON object");
        return;
    }
    candidate = s->model;
    config = qobject_to(QDict, parsed);
    for (const QDictEntry *entry = qdict_first(config); entry;
         entry = qdict_next(config, entry)) {
        int relay;

        key = qdict_entry_key(entry);
        value = qdict_entry_value(entry);
        if (sscanf(key, "relay%d", &relay) != 1 || relay < 1 ||
            relay > RELAY_COUNT || strlen(key) != strlen("relay1")) {
            error_setg(errp, "invalid relay key '%s' in error-configuration", key);
            return;
        }
        if (qobject_type(value) != QTYPE_QSTRING) {
            error_setg(errp, "%s must be a string", key);
            return;
        }
        GartenNodeRelayMode mode;

        if (gartennode_relay_model_parse_mode(
                qstring_get_str(qobject_to(QString, value)), &mode) != 0 ||
            gartennode_relay_model_set_mode(&candidate, relay - 1, mode) != 0) {
            error_setg(errp, "%s must be Normal, Stay OPEN, or Stay CLOSE", key);
            return;
        }
    }
    s->model = candidate;
    g_free(s->error_configuration);
    s->error_configuration = g_strdup(json);
}

static void relay_get_configuration(Object *obj, Visitor *v, const char *name,
                                    void *opaque, Error **errp)
{
    IOModulRelayBank *s = GARTENNODE_IOMODUL_RELAY_BANK(obj);
    char *value = g_strdup(s->error_configuration ?: "{}");

    visit_type_str(v, name, &value, errp);
    g_free(value);
}

static bool relay_contact_state(Object *obj, unsigned int relay, Error **errp)
{
    IOModulRelayBank *s = GARTENNODE_IOMODUL_RELAY_BANK(obj);
    Object *pcf = object_resolve_path("/machine/peripheral/pcf8575", NULL);
    uint64_t latch;
    bool energized;

    if (!pcf) {
        error_setg(errp, "I/O module PCF8575 is not available");
        return false;
    }
    latch = object_property_get_uint(pcf, "output-latch", errp);
    if (*errp) {
        return false;
    }
    /* The firmware drives active-low PCF8575 outputs: zero energizes the coil. */
    energized = (latch & (1U << relay)) == 0;
    {
        bool contact_closed;

        if (gartennode_relay_model_contact(&s->model, relay, energized,
                                           &contact_closed) != 0) {
            error_setg(errp, "invalid relay model index");
            return false;
        }
        return contact_closed;
    }
}

#define DEFINE_CONTACT_PROPERTY(n) \
    static void relay_get_contact_##n(Object *obj, Visitor *v, \
                                      const char *name, void *opaque, \
                                      Error **errp) \
    { \
        bool value = relay_contact_state(obj, n - 1, errp); \
        if (!*errp) { \
            visit_type_bool(v, name, &value, errp); \
        } \
    }

DEFINE_CONTACT_PROPERTY(1)
DEFINE_CONTACT_PROPERTY(2)
DEFINE_CONTACT_PROPERTY(3)
DEFINE_CONTACT_PROPERTY(4)
DEFINE_CONTACT_PROPERTY(5)
DEFINE_CONTACT_PROPERTY(6)
DEFINE_CONTACT_PROPERTY(7)
DEFINE_CONTACT_PROPERTY(8)

static void iomodul_relay_bank_init(Object *obj)
{
    IOModulRelayBank *s = GARTENNODE_IOMODUL_RELAY_BANK(obj);

    gartennode_relay_model_init(&s->model, RELAY_COUNT);
    s->error_configuration = g_strdup("{}");
    object_property_add(obj, "error-configuration", "str",
                        relay_get_configuration, relay_set_configuration,
                        NULL, NULL);
#define ADD_CONTACT_PROPERTY(n) \
    object_property_add(obj, "contact-state-" #n, "bool", \
                        relay_get_contact_##n, NULL, NULL, NULL)
    ADD_CONTACT_PROPERTY(1);
    ADD_CONTACT_PROPERTY(2);
    ADD_CONTACT_PROPERTY(3);
    ADD_CONTACT_PROPERTY(4);
    ADD_CONTACT_PROPERTY(5);
    ADD_CONTACT_PROPERTY(6);
    ADD_CONTACT_PROPERTY(7);
    ADD_CONTACT_PROPERTY(8);
#undef ADD_CONTACT_PROPERTY
}

static void iomodul_relay_bank_finalize(Object *obj)
{
    IOModulRelayBank *s = GARTENNODE_IOMODUL_RELAY_BANK(obj);

    g_free(s->error_configuration);
}

static const TypeInfo iomodul_relay_bank_type = {
    .name = TYPE_GARTENNODE_IOMODUL_RELAY_BANK,
    .parent = TYPE_OBJECT,
    .instance_size = sizeof(IOModulRelayBank),
    .instance_init = iomodul_relay_bank_init,
    .instance_finalize = iomodul_relay_bank_finalize,
    .interfaces = (const InterfaceInfo[]) {
        { TYPE_USER_CREATABLE },
        { }
    }
};

static void iomodul_relay_bank_register_types(void)
{
    type_register_static(&iomodul_relay_bank_type);
}

type_init(iomodul_relay_bank_register_types)
