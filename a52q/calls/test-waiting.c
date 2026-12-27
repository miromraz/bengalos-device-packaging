/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Use the provider's methods with synthetic calls, a proxy cache and
 * deferred replies. Neither ModemManager nor a D-Bus service is used. */
#include <gio/gio.h>

typedef enum {
  MM_CALL_STATE_UNKNOWN,
  MM_CALL_STATE_DIALING,
  MM_CALL_STATE_RINGING_OUT,
  MM_CALL_STATE_RINGING_IN,
  MM_CALL_STATE_ACTIVE,
  MM_CALL_STATE_HELD,
  MM_CALL_STATE_WAITING,
  MM_CALL_STATE_TERMINATED
} MMCallState;

typedef struct {
  const char *path;
  MMCallState state;
} MMCall;
typedef MMCall CallsMMCall;

typedef struct {
  const char * const *voice;
  GHashTable *calls;
  gboolean answering;
  unsigned refs;
} CallsMMOrigin;

static unsigned ordinary, switches, errors, unavailable_count;
static gboolean success;
static GObject *source;
static GAsyncReadyCallback callback;
static CallsMMOrigin *owner;

static void
release (CallsMMOrigin *origin)
{
  g_assert_true (origin == owner);
  g_assert_cmpuint (origin->refs, ==, 2);
  origin->refs--;
}

G_DEFINE_AUTOPTR_CLEANUP_FUNC (CallsMMOrigin, release)

static void
queue (gpointer proxy, GCancellable *unused, GAsyncReadyCallback cb,
       CallsMMOrigin *origin)
{
  g_assert_null (callback);
  g_assert_true (origin->answering);
  g_assert_cmpuint (origin->refs, ==, 2);
  owner = origin;
  source = proxy;
  callback = cb;
}

static void
reply (gboolean accepted)
{
  success = accepted;
  g_assert_nonnull (callback);
  callback (source, NULL, owner);
  callback = NULL;
  g_assert_false (owner->answering);
  g_assert_cmpuint (owner->refs, ==, 1);
}

#undef g_object_ref
#define g_object_ref(self) ((self)->refs++, (self))
#define calls_mm_call_get_object_path(c) ((c)->path)
#define calls_mm_call_get_proxy(c) (c)
#define mm_call_get_state(c) ((c)->state)
#define MM_GDBUS_MODEM_VOICE(v) (v)
#define mm_gdbus_modem_voice_get_calls(v) (v)
#define MM_IS_MODEM_VOICE(v) ((void *) (v) == (void *) owner->voice)
#define mm_modem_voice_hold_and_accept(v,...) \
  do { switches++; queue ((void *) (v), __VA_ARGS__); } while (0)
#define mm_call_accept(c,...) \
  do { ordinary++; queue ((c), __VA_ARGS__); } while (0)
#define mm_modem_voice_hold_and_accept_finish(...) (success)
#define mm_call_accept_finish(...) (success)
#define CALLS_ERROR(...) (++errors)
#define CALLS_EMIT_MESSAGE(...) (++unavailable_count)
#include "dispatch.inc"

int
main (void)
{
  const char *pair[] = { "A", "B", NULL };
  const char *alone[] = { "A", NULL };
  CallsMMCall a = { "A", MM_CALL_STATE_RINGING_IN };
  CallsMMCall b = { "B", MM_CALL_STATE_ACTIVE };
  CallsMMCall stale = { "A", MM_CALL_STATE_HELD };
  g_autoptr (GHashTable) calls = g_hash_table_new (g_str_hash, g_str_equal);
  CallsMMOrigin o = { alone, calls, FALSE, 1 };

  g_hash_table_insert (calls, (char *) a.path, &a);
  calls_mm_origin_answer (&o, &a);
  g_assert_true ((void *) source == &a);
  calls_mm_origin_answer (&o, &a);
  g_assert_cmpuint (ordinary, ==, 1);
  reply (TRUE);
  o.voice = pair;
  a.state = MM_CALL_STATE_WAITING;
  calls_mm_origin_answer (&o, &a); /* incomplete cache */
  g_assert_cmpuint (unavailable_count, ==, 1);
  g_hash_table_insert (calls, (char *) b.path, &b);
  calls_mm_origin_answer (&o, &stale);
  g_assert_null (callback);
  o.voice = alone;
  calls_mm_origin_answer (&o, &b);
  b.state = MM_CALL_STATE_WAITING;
  calls_mm_origin_answer (&o, &b);
  g_assert_null (callback);

  o.voice = pair;
  for (int target = 0; target < 8; target++) {
    for (int peer = 0; peer < 8; peer++) {
      a.state = target;
      b.state = peer;
      gboolean ring = target == MM_CALL_STATE_RINGING_IN;
      gboolean resume = target == MM_CALL_STATE_HELD;
      gboolean wait = target == MM_CALL_STATE_WAITING;
      gboolean safe = peer == MM_CALL_STATE_ACTIVE || peer == MM_CALL_STATE_TERMINATED;
      gboolean change = (resume && safe) || (wait && (safe || peer == MM_CALL_STATE_HELD));
      unsigned before = switches, before_ring = ordinary;
      calls_mm_origin_answer (&o, &a);
      g_assert_cmpuint (switches, ==, before + change);
      g_assert_cmpuint (ordinary, ==, before_ring + ring);
      if (ring || change) {
        g_assert_true ((void *) source == (ring ? (void *) &a : (void *) pair));
        calls_mm_origin_answer (&o, &b); /* duplicate while pending */
        reply (FALSE);
        calls_mm_origin_answer (&o, &a);
        reply (TRUE);
      } else {
        g_assert_null (callback);
        g_assert_false (o.answering);
      }
    }
  }
  g_assert_cmpuint (errors, ==, 13);
  o.voice = alone;
  a.state = MM_CALL_STATE_HELD;
  calls_mm_origin_answer (&o, &a);
  g_hash_table_remove_all (calls);
  reply (TRUE);
  g_assert_cmpuint (o.refs, ==, 1);
  g_print ("PASS dispatch matrix (64), missing and stale calls, pending replies, refusal and retry\n");
  return 0;
}
