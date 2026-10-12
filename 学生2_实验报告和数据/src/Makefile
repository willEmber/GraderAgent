CC ?= gcc
CFLAGS = -std=c11 -O2 -Wall -Wextra -pedantic
LDFLAGS = -static
TARGET = recognizer

all: $(TARGET)

$(TARGET): recognizer.c
	$(CC) $(CFLAGS) $< -lm $(LDFLAGS) -o $(TARGET).exe

clean:
	rm -f $(TARGET).exe

.PHONY: all clean
