#pragma once
#include <cstddef>
extern "C" {
struct cJSON {cJSON *next,*prev,*child;int type;char *valuestring;int valueint;double valuedouble;char *string;};
const cJSON *cJSON_GetObjectItemCaseSensitive(const cJSON*,const char*);
char *cJSON_GetStringValue(const cJSON*);
int cJSON_IsNumber(const cJSON*);
int cJSON_IsObject(const cJSON*);
int cJSON_IsNull(const cJSON*);
int cJSON_IsString(const cJSON*);
cJSON *cJSON_ParseWithLengthOpts(const char*,size_t,const char**,int);
void cJSON_Delete(cJSON*);
}
