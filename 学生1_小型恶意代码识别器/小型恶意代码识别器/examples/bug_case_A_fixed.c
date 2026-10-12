/* 修复教师案例 A：两个比例字段为下标 3、4。 */
#include <stdio.h>
typedef struct { double features[5]; int label; } Sample;
static int validate_fixed(const Sample *s) {
    if (s->label != 0 && s->label != 1) return 2;
    if (s->features[3] < 0 || s->features[3] > 1 ||
        s->features[4] < 0 || s->features[4] > 1) return 3;
    return 0;
}
int main(void) {
    Sample invalid = {{8192, 42, 0.5, 0.2, 1.3}, 1};
    Sample valid = {{8192, 42, 3.8, 0.2, 0.02}, 0};
    int rejected = validate_fixed(&invalid), accepted = validate_fixed(&valid);
    printf("fixed_invalid_result=%d; expected=3\nfixed_valid_result=%d; expected=0\n", rejected, accepted);
    return rejected == 3 && accepted == 0 ? 0 : 1;
}
