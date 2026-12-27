from __future__ import annotations

# Siemens CX70 FW56 symbols gathered from historical Function Library / swilib patches.
# Addresses with bit0=1 are Thumb entry points. FS functions used by LiveFS are ARM.
CX70_FW56 = {
    "malloc": {"address": 0xA0820F98, "sig": "void *malloc(unsigned int size)", "mode": "arm"},
    "mfree": {"address": 0xA0821000, "sig": "void mfree(void *ptr)", "mode": "arm"},
    "strcmp": {"address": 0xA16EF3BC, "sig": "int strcmp(const char *a, const char *b)", "mode": "arm"},
    "memset": {"address": 0xA16EEDB8, "sig": "void *memset(void *s, int c, int n)", "mode": "arm"},
    "fopen": {"address": 0xA113B324, "sig": "int fopen(const char *name, uint flags, uint mode, uint *err)", "mode": "arm"},
    "fread": {"address": 0xA113B364, "sig": "int fread(int fd, void *buf, int count, uint *err)", "mode": "arm"},
    "fwrite": {"address": 0xA113B44C, "sig": "uint fwrite(int fd, const void *buf, int count, uint *err)", "mode": "arm"},
    "fclose": {"address": 0xA113B278, "sig": "void fclose(int fd, uint *err)", "mode": "arm"},
    "fflush": {"address": 0xA113B2A8, "sig": "int fflush(int fd, uint *err)", "mode": "arm"},
    "lseek": {"address": 0xA113B2D8, "sig": "uint lseek(int fd, uint off, uint origin, uint *err, uint *err2)", "mode": "arm"},
    "setfilesize": {"address": 0xA113B3A4, "sig": "int setfilesize(int fd, uint size, uint *err)", "mode": "arm"},
    "unlink": {"address": 0xA113B210, "sig": "int unlink(const char *name, uint *err)", "mode": "arm"},
    "mkdir": {"address": 0xA113B108, "sig": "int mkdir(const char *name, uint *err)", "mode": "arm"},
    "fmove": {"address": 0xA113B138, "sig": "int fmove(char *src, char *dst, uint *err)", "mode": "arm"},
    "rmdir": {"address": 0xA113B170, "sig": "int rmdir(char *name, uint *err)", "mode": "arm"},
    "truncate": {"address": 0xA113B414, "sig": "int truncate(int fd, int len, int *err)", "mode": "arm"},
    "isdir": {"address": 0xA113B0D8, "sig": "int isdir(char *name, uint *err)", "mode": "arm"},
    "FindFirstFile": {"address": 0xA113B05C, "sig": "int FindFirstFile(DIR_ENTRY *de, char *mask, uint *err)", "mode": "arm"},
    "FindNextFile": {"address": 0xA113B098, "sig": "int FindNextFile(DIR_ENTRY *de, uint *err)", "mode": "arm"},
    "FindClose": {"address": 0xA113AFE4, "sig": "int FindClose(DIR_ENTRY *de, uint *err)", "mode": "arm"},
    "GetFileStats": {"address": 0xA113B1D8, "sig": "int GetFileStats(const char *name, void *stat, uint *err)", "mode": "arm"},
    "GetFreeFlexSpace": {"address": 0xA113AF74, "sig": "int GetFreeFlexSpace(int drive, uint *err)", "mode": "arm"},
    "GetTotalFlexSpace": {"address": 0xA113B538, "sig": "int GetTotalFlexSpace(int drive, uint *err)", "mode": "arm"},
    "GetATCmdString": {"address": 0xA0B78D51, "sig": "GetATCmdString", "mode": "thumb"},
    "OriginalATCGSN": {"address": 0xA0AD4327, "sig": "OriginalATCGSN", "mode": "thumb"},
    "PostAtCommand": {"address": 0xA0B786ED, "sig": "PostAtCommand", "mode": "thumb"},
    "SendATAnswerStr": {"address": 0xA0B79E0B, "sig": "SendATAnswerStr", "mode": "thumb"},
}

A_ReadOnly = 0
A_WriteOnly = 1
A_ReadWrite = 2
A_NoShare = 4
A_Append = 8
A_Exclusive = 0x10
A_MMCStream = 0x20
A_Create = 0x100
A_Truncate = 0x200
A_FailCreateOnExist = 0x400
A_FailOnReopen = 0x800
P_WRITE = 0x100
P_READ = 0x80
FA_DIRECTORY = 0x10
