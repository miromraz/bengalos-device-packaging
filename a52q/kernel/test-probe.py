"""Run the actual ID read blocks with synthetic bus replies, before and after the patch."""
import pathlib
import subprocess
import tempfile
import sys

repo = sys.argv[1]
def source(sensor, rev):
    return subprocess.check_output(['git', '-C', repo, 'show',
        f'{rev}:drivers/media/i2c/{sensor}.c'], text=True)

def block(text, start, end):
    return text[text.index(start):text.index(end, text.index(start))]

for revision, retry in [('a52q-review27', 0), ('a52q-review27-probe', 1)]:
    gc = source('gc5035', revision)
    uw = source('s5k3l6xx', revision)
    code = r"""
#include <errno.h>
#include <assert.h>
#include <stddef.h>
#define dev_dbg(...) ((void)0)
#define dev_err(...) ((void)0)
#define dev_err_probe(...) ((void)0)
#define GC5035_REG_CHIP_ID_H 0
#define GC5035_REG_CHIP_ID_L 1
#define GC5035_CHIP_ID 0x5035
#define GC5035_ID(h, l) (((h) << 8) | (l))
#define S5K3L6XX_CHIP_ID 0x30c6
#define S5K3L6XX_REG_CHIP_ID 0
typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned long long u64;
struct device {int x;};
struct i2c_client {struct device dev;};
struct gc5035 {struct i2c_client *client;};
static int replies[4], count;
static int gc5035_read_reg(struct gc5035 *s, int reg, u8 *v) {
    assert(count < 4);
    int val = replies[count++];
    if (val < 0) return val;
    *v = val;
    return 0;
}
static void cci_read(void *map, int reg, u64 *id, int *err) {
    if (*err) return;
    assert(count < 2);
    int val = replies[count++];
    if (val < 0) *err = val;
    else *id = val;
}
""" + block(gc, 'static int gc5035_check_sensor_id(', 'static int gc5035_get_hwcfg(') + """
static int macro(void) {
    int ret;
    struct i2c_client c, *client = &c;
    struct gc5035 g = {client}, *gc5035 = &g;
""" + block(gc, 'ret = gc5035_check_sensor_id(gc5035, client);', 'goto err_power_off;') + """
    return ret;
    }
    return 0;
}
static int wide(void) {
    int ret = 0;
    u64 id = 0;
    struct {void *regmap;} sensor = {NULL}, *s = &sensor;
""" + block(uw, 'cci_read(s->regmap, S5K3L6XX_REG_CHIP_ID', 'goto err_power;') + """
    return ret;
    }
    return 0;
}
#define CASE(fn, rc, n, ...) do { \
    int a[4] = { __VA_ARGS__ }; \
    for (count=0;count<4;count++) replies[count]=a[count]; \
    count=0; assert(fn()==(rc)); assert(count==(n)); } while(0)
int main(void) {
    int t = -ETIMEDOUT, r = RETRY;
    CASE(macro,0,2,0x50,0x35);
    CASE(macro,-EINVAL,2,0x50,0);
    CASE(macro,-ENXIO,1,-ENXIO);
    CASE(macro,r?0:t,1+2*r,t,0x50,0x35);
    CASE(macro,r?0:t,2+2*r,0x50,t,0x50,0x35);
    CASE(macro,t,1+r,t,t);
    CASE(macro,r?-EIO:t,1+r,t,-EIO);
    CASE(wide,0,1,0x30c6);
    CASE(wide,-ENODEV,1,0x1234);
    CASE(wide,-EIO,1,-EIO);
    CASE(wide,r?0:t,1+r,t,0x30c6);
    CASE(wide,t,1+r,t,t);
    CASE(wide,r?-ENODEV:t,1+r,t,0);
}
"""
    with tempfile.TemporaryDirectory() as temp:
        binary = pathlib.Path(temp) / 'probe'
        subprocess.run(['cc', '-std=c11', '-DRETRY='+str(retry), '-x', 'c', '-', '-o', binary],
                       input=code, text=True, check=True)
        subprocess.run([binary], check=True)
        print(revision, '13 cases passed')
