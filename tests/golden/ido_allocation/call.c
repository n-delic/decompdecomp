extern int h(int);
int f(int a, int b) {
    int x = a * 3;
    int y = b + 7;
    int k;
    for (k = 0; k < 10; k++) {
        y += h(y);
    }
    return x + h(x) + y;
}
