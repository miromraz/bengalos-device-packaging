/* SPDX-License-Identifier: GPL-3.0-or-later
 * Exercise the selector's set_party with real GObject bindings and signals.
 * The call and label are separate instances of this small test double.
 */
#include <glib-object.h>

typedef struct {
  GObject parent;
  const char *name;
  const char *id;
  char label[64];
} Probe;
typedef GObjectClass ProbeClass;
G_DEFINE_TYPE (Probe, probe, G_TYPE_OBJECT)

enum { PROP_NAME = 1, PROP_ID, PROP_LABEL };

static void
get_property (GObject *object, guint prop, GValue *value, GParamSpec *pspec)
{
  Probe *call = (Probe *) object;
  g_value_set_string (value, prop == PROP_NAME ? call->name : call->id);
}

static void
set_property (GObject *object, guint prop, const GValue *value, GParamSpec *pspec)
{
  Probe *label = (Probe *) object;
  const char *text = g_value_get_string (value);
  g_assert_cmpuint (prop, ==, PROP_LABEL);
  g_strlcpy (label->label, text ? text : "", sizeof label->label);
}

static void
probe_class_init (ProbeClass *klass)
{
  klass->get_property = get_property;
  klass->set_property = set_property;
  g_object_class_install_property (klass, PROP_NAME,
    g_param_spec_string ("display-name", NULL, NULL, NULL, G_PARAM_READABLE));
  g_object_class_install_property (klass, PROP_ID,
    g_param_spec_string ("id", NULL, NULL, NULL, G_PARAM_READABLE));
  g_object_class_install_property (klass, PROP_LABEL,
    g_param_spec_string ("label", NULL, NULL, NULL, G_PARAM_WRITABLE));
}

static void probe_init (Probe *self) {}

typedef Probe CuiCall;
typedef Probe GtkLabel;
typedef void GtkWidget;
typedef struct { CuiCall *display; GtkLabel *name; } CallsCallSelectorItem;
#define gtk_image_new_from_icon_name(icon) NULL
#define gtk_box_append(box, image) ((void) (image))
#define gtk_widget_set_visible(image, visible) ((void) (image))
#define cui_call_display_get_call(display) (display)
#define cui_call_get_display_name(call) ((call)->name)
#define cui_call_get_id(call) ((call)->id)
#define gtk_label_set_text(label, text) g_object_set ((label), "label", (text), NULL)
#define _(text) (text)
#include "selector.inc"

int
main (void)
{
  CuiCall *call = g_object_new (probe_get_type (), NULL);
  GtkLabel *label = g_object_new (probe_get_type (), NULL);
  CallsCallSelectorItem item = { call, label };

  call->id = "+12025550123";
  set_party (&item);
#ifdef BASELINE
  g_assert_cmpstr (label->label, ==, "");
#else
  g_assert_cmpstr (label->label, ==, "+12025550123");
#endif
  call->name = "Test contact";
  g_object_notify (G_OBJECT (call), "display-name");
  g_assert_cmpstr (label->label, ==, "Test contact");
  call->id = "+12025550124";
  g_object_notify (G_OBJECT (call), "id");
  g_assert_cmpstr (label->label, ==, "Test contact");
  call->name = "";
  g_object_notify (G_OBJECT (call), "display-name");
#ifdef BASELINE
  g_assert_cmpstr (label->label, ==, "");
  g_print ("Reproduced blank selector with caller ID before and after a name change\n");
#else
  g_assert_cmpstr (label->label, ==, "+12025550124");
  call->id = NULL;
  g_object_notify (G_OBJECT (call), "id");
  g_assert_cmpstr (label->label, ==, "Unknown");
  call->id = "+12025550125";
  g_object_notify (G_OBJECT (call), "id");
  g_assert_cmpstr (label->label, ==, "+12025550125");
  g_print ("Selector name, number, withheld ID and ID notification passed\n");
#endif
  g_object_unref (label);
  call->name = NULL;
  g_object_notify (G_OBJECT (call), "display-name");
  g_object_unref (call);
  return 0;
}
