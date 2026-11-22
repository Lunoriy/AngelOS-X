// SPDX-License-Identifier: GPL-2.0-only
/*
 * angelos_ident - AngelOS! identity module
 *
 * Exposes the distribution identity through /dev/angelos (read-only) and
 * /sys/kernel/angelos/identity. This is the reference out-of-tree module of
 * AngelOS! Kernel 1.0 (Fable) and validates the module build pipeline.
 */

#include <linux/fs.h>
#include <linux/init.h>
#include <linux/kernel.h>
#include <linux/kobject.h>
#include <linux/miscdevice.h>
#include <linux/module.h>
#include <linux/string.h>
#include <linux/sysfs.h>
#include <linux/uaccess.h>
#include <linux/utsname.h>

#define ANGELOS_NAME "AngelOS!"
#define ANGELOS_VERSION "1.0"
#define ANGELOS_KERNEL_VERSION "1.0"
#define ANGELOS_CODENAME "Fable"
#define ANGELOS_IDENT_MAX 192

static char angelos_identity[ANGELOS_IDENT_MAX];
static struct kobject *angelos_kobj;

static ssize_t identity_show(struct kobject *kobj, struct kobj_attribute *attr,
			     char *buf)
{
	return sysfs_emit(buf, "%s\n", angelos_identity);
}

static struct kobj_attribute identity_attr = __ATTR_RO(identity);

static struct attribute *angelos_attrs[] = {
	&identity_attr.attr,
	NULL,
};

static const struct attribute_group angelos_group = {
	.attrs = angelos_attrs,
};

static ssize_t angelos_read(struct file *file, char __user *buf, size_t count,
			    loff_t *ppos)
{
	return simple_read_from_buffer(buf, count, ppos, angelos_identity,
				       strlen(angelos_identity));
}

static const struct file_operations angelos_fops = {
	.owner = THIS_MODULE,
	.read = angelos_read,
};

static struct miscdevice angelos_misc = {
	.minor = MISC_DYNAMIC_MINOR,
	.name = "angelos",
	.fops = &angelos_fops,
	.mode = 0444,
};

static int __init angelos_ident_init(void)
{
	int ret;

	scnprintf(angelos_identity, sizeof(angelos_identity),
		  "%s Kernel %s (%s) - %s\n", ANGELOS_NAME,
		  ANGELOS_KERNEL_VERSION, ANGELOS_CODENAME,
		  utsname()->release);

	ret = misc_register(&angelos_misc);
	if (ret) {
		pr_err("angelos_ident: cannot register /dev/angelos (%d)\n", ret);
		return ret;
	}

	angelos_kobj = kobject_create_and_add("angelos", kernel_kobj);
	if (!angelos_kobj) {
		misc_deregister(&angelos_misc);
		return -ENOMEM;
	}

	ret = sysfs_create_group(angelos_kobj, &angelos_group);
	if (ret) {
		kobject_put(angelos_kobj);
		misc_deregister(&angelos_misc);
		return ret;
	}

	pr_info("angelos_ident: %s", angelos_identity);
	return 0;
}

static void __exit angelos_ident_exit(void)
{
	sysfs_remove_group(angelos_kobj, &angelos_group);
	kobject_put(angelos_kobj);
	misc_deregister(&angelos_misc);
}

module_init(angelos_ident_init);
module_exit(angelos_ident_exit);

MODULE_AUTHOR("AngelOS! Kernel Team <kernel@angelos.invalid>");
MODULE_DESCRIPTION("AngelOS! Kernel identity via /dev/angelos and /sys/kernel/angelos");
MODULE_LICENSE("GPL");
MODULE_VERSION(ANGELOS_KERNEL_VERSION);
